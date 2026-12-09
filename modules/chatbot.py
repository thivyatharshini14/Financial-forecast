"""
Chat assistant logic.

* If an API key is configured, questions go to the Claude agent (which calls the Python tools).
* If not (or if the AI call fails), a built-in rule-based assistant answers common questions by
  calling the SAME Python tools, so the chat stays useful offline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from modules.agent_tools import FinancialToolkit
from modules.ai_agent import AgentError, FinSightAgent
from modules.financial_calculations import METRICS
from modules.forecasting import ForecastError, generate_forecast
from utils.helpers import (
    find_months_in_text, format_lakhs, format_pct, format_pp, format_signed_lakhs, is_missing,
    mentions_any_month,
)

EXAMPLE_QUESTIONS = [
    "What is our total revenue in March?",
    "Which month achieved the highest revenue?",
    "Why did Gross Margin decrease?",
    "Which expenses exceeded the budget?",
    "What is our forecasted revenue for June?",
    "How is our EBITDA performing?",
    "What are the major financial risks?",
]


_CONCEPTS = {
    "ebitda margin": "**EBITDA margin** = EBITDA / Revenue x 100. It shows how much operating profit (before interest, tax, depreciation and amortisation) you keep from each rupee of revenue.",
    "ebitda": "**EBITDA** = Gross Profit - SG&A - R&D (in this app). It is a measure of operating profitability before interest, tax, depreciation and amortisation.",
    "gross margin": "**Gross margin %** = (Revenue - Cost of Sales) / Revenue x 100. It shows how much of each rupee of revenue is left after the direct cost of delivering your service.",
    "variance": "**Variance** = Actual - Budget. For revenue and profit, above budget is favourable; for expenses, above budget is unfavourable.",
    "cogs": "**COGS / Cost of Sales** is the direct cost of delivering your product or service (for an IT company: mainly delivery staff and sub-contractors).",
    "sg&a": "**SG&A** is Selling, General & Administrative expense: sales, marketing, management and office costs.",
    "sga": "**SG&A** is Selling, General & Administrative expense: sales, marketing, management and office costs.",
}


@dataclass
class ChatAnswer:
    text: str
    source: str                                   # "AI (Claude)" or "Built-in"
    tools_used: list[dict] = field(default_factory=list)
    notice: Optional[str] = None


def answer_question(question: str, toolkit: FinancialToolkit, agent: Optional[FinSightAgent],
                    history: Optional[list[dict]] = None) -> ChatAnswer:
    """Answer with Claude when possible, otherwise with the built-in assistant."""
    notice = None
    if agent is not None and agent.is_available:
        try:
            result = agent.ask(question, history)
            return ChatAnswer(result.answer, "AI (Claude)", result.tools_used)
        except AgentError as exc:
            notice = f"AI unavailable: {exc} Showing the built-in (non-AI) answer instead."
        except Exception as exc:   # never let the chat page crash
            notice = f"AI unavailable ({exc}). Showing the built-in (non-AI) answer instead."
    elif agent is not None:
        notice = f"{agent.unavailable_reason} Using the built-in (non-AI) assistant."
    try:
        text, tools = rule_based_answer(question, toolkit)
    except Exception as exc:
        text, tools = f"Sorry, I could not answer that from the uploaded data ({exc}).", []
    return ChatAnswer(text, "Built-in", tools, notice)


# ---------------------------------------------------------------- built-in assistant
def _fmt(key: str, value) -> str:
    if is_missing(value):
        return "N/A"
    return format_pct(value) if METRICS[key].unit == "pct" else format_lakhs(value)


def _detect_metric(q: str, default: str = "Revenue") -> str:
    order = [("ebitda margin", "EBITDA_Margin"), ("ebitda", "EBITDA"), ("gross margin", "Gross_Margin"),
             ("gross profit", "Gross_Profit"), ("cost of sales", "COGS"), ("cogs", "COGS"),
             ("sg&a", "SGA"), ("sga", "SGA"), ("selling", "SGA"), ("r&d", "RD"), ("research", "RD"),
             ("revenue", "Revenue"), ("sales", "Revenue")]
    for phrase, key in order:
        if phrase in q:
            return key
    return default


def rule_based_answer(question: str, toolkit: FinancialToolkit) -> tuple[str, list[dict]]:
    """Keyword-driven answers built from the Python tools. Returns (markdown text, tools used)."""
    q = question.lower()
    tools: list[dict] = []

    def call(name: str, **args):
        tools.append({"name": name, "input": args})
        return toolkit.run_tool(name, args)

    def failed(result) -> Optional[str]:
        return result["error"] if isinstance(result, dict) and "error" in result else None

    q_words = set(re.findall(r"[a-z&]+", q))
    if q_words & {"hi", "hello", "hey"} and len(q_words) <= 4:
        return ("Hi! 👋 I'm FinSight AI. Ask me about revenue, gross margin, EBITDA, budget variances, "
                "forecasts or risks in your uploaded data."), tools
    if re.search(r"\b(what is|what's|define|explain|meaning of)\b", q) and "our" not in q_words:
        for term, text in _CONCEPTS.items():
            if term in q:
                return text, tools

    labels = toolkit.month_labels
    try:
        fc_labels = generate_forecast(toolkit.df).forecast["Month"].tolist()
    except ForecastError:
        fc_labels = []
    hist_months = find_months_in_text(question, labels)
    fc_months = [m for m in find_months_in_text(question, fc_labels) if m not in hist_months]
    wants_forecast = any(w in q for w in ("forecast", "predict", "projection", "next month", "next quarter",
                                           "expected", "outlook")) or (fc_months and not hist_months)

    # ---- a month that is in neither the data nor the forecast window ----------------------
    if mentions_any_month(question) and not hist_months and not fc_months:
        window = f"{fc_labels[0]} to {fc_labels[-1]}" if fc_labels else "none"
        return (f"That month is not available. The uploaded data covers {labels[0]} to {labels[-1]}, and the "
                f"3-month forecast covers {window}. I will not guess figures outside these periods."), tools

    # ---- forecast -------------------------------------------------------------------
    if wants_forecast:
        result = call("generate_forecast")
        if failed(result):
            return f"I could not produce a forecast: {failed(result)}", tools
        key = _detect_metric(q)
        rows = {r["Month"]: r for r in result["forecast"]}
        chosen = fc_months or list(rows)
        parts = ", ".join(f"{m}: **{_fmt(key, rows[m][key])}**" for m in chosen)
        text = (f"**Forecast {METRICS[key].label}** ({result['method']}): {parts}.\n\n"
                f"This is a statistical estimate based on {len(labels)} month(s) of history - not a guarantee. "
                f"Key assumptions: {result['assumptions'][2]}")
        if hist_months and not fc_months:
            text += f"\n\nNote: {', '.join(hist_months)} is already in your historical data."
        return text, tools

    # ---- risks / summary ------------------------------------------------------------------
    if "risk" in q or "concern" in q or "worry" in q:
        result = call("generate_management_summary")
        risks = result["rule_based_observations"]["Potential Financial Risks"]
        return "**Potential financial risks (from automated checks):**\n" + "\n".join(f"- {r}" for r in risks), tools

    # ---- EBITDA -------------------------------------------------------------------------------
    if "ebitda" in q:
        result = call("perform_variance_analysis", metric="EBITDA")
        margin = call("perform_variance_analysis", metric="EBITDA Margin")
        if failed(result):
            return failed(result), tools
        overall = next(r for r in result["rows"] if r["Month"] == "Overall")
        months = [r for r in result["rows"] if r["Month"] != "Overall"]
        mrow = next(r for r in margin["rows"] if r["Month"] == "Overall")
        trend = "; ".join(f"{r['Month']}: {format_lakhs(r['Actual'])} (budget {format_lakhs(r['Budget'])})" for r in months)
        text = (f"**Total EBITDA: {format_lakhs(overall['Actual'])}** vs budget {format_lakhs(overall['Budget'])} "
                f"({format_signed_lakhs(overall['Variance'])}, {format_pct(overall['Variance_Pct'], signed=True)}) - "
                f"**{overall['Status'].lower()}**.\n\n"
                f"EBITDA margin: {format_pct(mrow['Actual'])} vs {format_pct(mrow['Budget'])} budgeted "
                f"({format_pp(mrow['Variance'])}).\n\nBy month: {trend}.")
        return text, tools

    # ---- gross margin / gross profit -------------------------------------------------------------
    if "margin" in q or "gross profit" in q:
        trends = call("get_financial_trends")["trends"]["Gross_Margin"]
        perf = call("get_monthly_performance")["rows"]
        series = ", ".join(f"{m} {format_pct(v)}" for m, v in trends["values"].items())
        cogs_share = ", ".join(f"{r['Month']} {format_pct(r['COGS_Actual'] / r['Revenue_Actual'] * 100)}"
                               for r in perf if r["Revenue_Actual"])
        text = (f"**Gross Margin by month:** {series}. Overall direction: **{trends['direction_first_to_last']}**.\n\n"
                f"Cost of Sales as % of revenue: {cogs_share}. "
                "When cost of sales grows faster than revenue, gross margin falls.\n\n"
                "The data shows *what* moved, not *why* - worth investigating pricing, delivery costs, "
                "utilisation and project mix.")
        return text, tools

    # ---- expenses over budget ---------------------------------------------------------------------
    if any(w in q for w in ("expense", "exceed", "over budget", "overspend", "unfavourable", "unfavorable", "cost")):
        result = call("perform_variance_analysis")
        expense_labels = {METRICS[k].label for k in ("COGS", "SGA", "RD")}
        over = [r for r in result["rows"] if r["Metric"] in expense_labels and r["Status"] == "Unfavourable"]
        if not over:
            return "No expense line (Cost of Sales, SG&A, R&D) exceeded its budget in the uploaded data.", tools
        overall = [r for r in over if r["Month"] == "Overall"]
        monthly = [r for r in over if r["Month"] != "Overall"]
        lines = ["**Expenses that exceeded budget:**"]
        lines += [f"- {r['Metric']} (total): {format_lakhs(r['Actual'])} vs {format_lakhs(r['Budget'])} budget "
                  f"({format_signed_lakhs(r['Variance'])}, {format_pct(r['Variance_Pct'], signed=True)})" for r in overall]
        if monthly:
            lines.append("\nBy month:")
            lines += [f"- {r['Month']} - {r['Metric']}: {format_signed_lakhs(r['Variance'])} over budget" for r in monthly]
        return "\n".join(lines), tools

    # ---- highest / lowest -------------------------------------------------------------------------------
    if any(w in q for w in ("highest", "lowest", "best", "worst", "peak", "maximum", "minimum")):
        key = _detect_metric(q)
        trend = call("get_financial_trends")["trends"][key]
        hi, lo = trend["highest_month"], trend["lowest_month"]
        return (f"**Highest {METRICS[key].label}:** {hi} ({_fmt(key, trend['values'][hi])}). "
                f"**Lowest:** {lo} ({_fmt(key, trend['values'][lo])})."), tools

    # ---- revenue / specific metric --------------------------------------------------------------------------
    if any(w in q for w in ("revenue", "sales", "profit", "sg&a", "sga", "r&d")):
        key = _detect_metric(q)
        if hist_months:
            perf = call("get_monthly_performance", month=hist_months[0])["rows"][0]
            actual, budget = perf[f"{key}_Actual"], perf[f"{key}_Budget"]
            return (f"**{METRICS[key].label} in {hist_months[0]}: {_fmt(key, actual)}** "
                    f"(budget {_fmt(key, budget)}; variance "
                    + (format_pp(actual - budget) if METRICS[key].unit == "pct" else format_signed_lakhs(actual - budget))
                    + ")."), tools
        kpi = call("calculate_kpis", basis="Actual")["kpis"]
        bud = call("calculate_kpis", basis="Budget")["kpis"]
        return (f"**Total {METRICS[key].label} ({labels[0]} to {labels[-1]}): {_fmt(key, kpi[key])}** "
                f"vs budget {_fmt(key, bud[key])}."), tools

    # ---- variance ---------------------------------------------------------------------------------------------
    if "variance" in q or "budget" in q:
        result = call("perform_variance_analysis")
        overall = [r for r in result["rows"] if r["Month"] == "Overall" and "%" not in r["Metric"]]
        lines = ["**Overall budget vs actual (all months):**"]
        lines += [f"- {r['Metric']}: {format_lakhs(r['Actual'])} vs {format_lakhs(r['Budget'])} "
                  f"({format_signed_lakhs(r['Variance'])}) - {r['Status'].lower()}" for r in overall]
        return "\n".join(lines), tools

    # ---- general summary ------------------------------------------------------------------------------------------
    if any(w in q for w in ("summary", "overview", "performance", "status", "how are we", "doing")):
        s = call("get_financial_summary")
        a, b = s["headline_actual"], s["headline_budget"]
        return (f"**{s['period']} overview:** revenue {format_lakhs(a['Revenue'])} (budget {format_lakhs(b['Revenue'])}), "
                f"gross margin {format_pct(a['Gross_Margin'])} (budget {format_pct(b['Gross_Margin'])}), "
                f"EBITDA {format_lakhs(a['EBITDA'])} (budget {format_lakhs(b['EBITDA'])}), "
                f"EBITDA margin {format_pct(a['EBITDA_Margin'])}."), tools

    return ("I'm the built-in assistant (no AI key is active), so I can answer questions about **revenue, "
            "gross margin, EBITDA, budget variances, expenses over budget, best/worst months, forecasts, and risks**. "
            "Try one of the example questions, or add your Anthropic API key to .env for free-form questions."), tools
