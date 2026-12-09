"""
Financial insights.

1. build_management_facts()        - collects ALL numbers (from the Python calculation modules).
2. generate_rule_based_insights()  - deterministic insights, works with no API key.
3. generate_ai_insights()          - asks Claude to write insights using ONLY the facts above;
                                     falls back to the rule-based version on any problem.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from modules.financial_calculations import (
    METRICS, analyze_trends, calculate_kpis, get_monthly_performance, get_period_text,
)
from modules.forecasting import FORECAST_DISCLAIMER, ForecastResult
from modules.variance_analysis import (
    FAVOURABLE, OVERALL_LABEL, UNFAVOURABLE, build_variance_table, ebitda_variance_bridge,
)
from utils.config import UNIT_DESCRIPTION
from utils.helpers import (
    format_lakhs, format_pct, format_pp, format_signed_lakhs, is_missing, to_jsonable,
)

SECTION_ORDER = [
    "Revenue Performance",
    "Expense Trends",
    "Gross Margin Analysis",
    "EBITDA Analysis",
    "Budget Variance Explanations",
    "Potential Financial Risks",
    "Areas Requiring Management Attention",
    "Suggested Questions for Further Investigation",
]


@dataclass
class InsightsResult:
    markdown: str
    source: str                      # "AI (Claude)" or "Rule-based"
    notice: Optional[str] = None     # e.g. why the AI was not used


# ---------------------------------------------------------------- facts
def build_management_facts(df: pd.DataFrame, forecast: Optional[ForecastResult] = None,
                           company_name: str = "", is_simulated: bool = True) -> dict:
    """Every figure the insights/AI may use. All values come from Python calculations."""
    actual = calculate_kpis(df, "Actual")
    budget = calculate_kpis(df, "Budget")
    table = build_variance_table(df)
    overall = table[table["Month"] == OVERALL_LABEL]
    monthly = get_monthly_performance(df).drop(columns=["Month_Date"])
    facts = {
        "company": company_name,
        "data_is_simulated": bool(is_simulated),
        "units": f"Amounts in {UNIT_DESCRIPTION}; margins in percent; variance for margins in percentage points",
        "period": get_period_text(df),
        "months_in_data": len(df),
        "kpis_actual": actual,
        "kpis_budget": budget,
        "overall_variance": overall[["Metric", "Budget", "Actual", "Variance", "Variance_Pct", "Status"]],
        "monthly_variance_unfavourable": table[(table["Status"] == UNFAVOURABLE)
                                               & (table["Month"] != OVERALL_LABEL)]
                                         [["Month", "Metric", "Budget", "Actual", "Variance", "Variance_Pct"]],
        "ebitda_variance_bridge": ebitda_variance_bridge(df),
        "monthly_performance": monthly,
        "trends_actual": analyze_trends(df, "Actual"),
    }
    if forecast is not None:
        facts["forecast"] = {
            "method": forecast.method_label,
            "months": forecast.forecast["Month"].tolist(),
            "values": forecast.forecast.drop(columns=["Month_Date", "Type"]),
            "assumptions": forecast.assumptions,
            "warnings": forecast.warnings,
        }
    return to_jsonable(facts)


# ---------------------------------------------------------------- rule-based insights
def _status_word(status: str) -> str:
    return {FAVOURABLE: "favourable", UNFAVOURABLE: "unfavourable"}.get(status, "on budget")


def _line_item_sentence(label: str, key: str, actual: dict, budget: dict) -> str:
    var = actual[key] - budget[key]
    pct = (var / abs(budget[key]) * 100) if budget[key] else float("nan")
    kind = METRICS[key].kind
    higher_good = kind in ("revenue", "profit")
    status = ("on budget" if abs(var) < 1e-9
              else "favourable" if (var > 0) == higher_good else "unfavourable")
    return (f"{label}: {format_lakhs(actual[key])} actual vs {format_lakhs(budget[key])} budget "
            f"({format_signed_lakhs(var)}, {format_pct(pct, signed=True)}) - {status}.")


def generate_rule_based_insights(df: pd.DataFrame, forecast: Optional[ForecastResult] = None,
                                 company_name: str = "", is_simulated: bool = True) -> dict[str, list[str]]:
    """Deterministic, number-driven insights. Statements describe WHAT happened, and suggest
    what to investigate - they never claim a cause the data cannot prove."""
    data = get_monthly_performance(df).sort_values("Month_Date").reset_index(drop=True)
    actual, budget = calculate_kpis(df, "Actual"), calculate_kpis(df, "Budget")
    trends = analyze_trends(df, "Actual")
    table = build_variance_table(df)
    bridge = ebitda_variance_bridge(df)
    months = data["Month"].tolist()
    first, last = months[0], months[-1]
    sections: dict[str, list[str]] = {name: [] for name in SECTION_ORDER}

    # ---- Revenue
    rev = sections["Revenue Performance"]
    rev.append(_line_item_sentence("Total revenue", "Revenue", actual, budget))
    missed = data.loc[data["Revenue_Actual"] < data["Revenue_Budget"], "Month"].tolist()
    if missed:
        rev.append("Revenue was below budget in " + (f"all {len(months)} months." if len(missed) == len(months)
                                                    else ", ".join(missed) + "."))
    else:
        rev.append("Revenue met or exceeded budget in every month.")
    rev_tr = trends["Revenue"]
    if len(months) > 1:
        moves = ", ".join(f"{m} {format_pct(c, signed=True)}" for m, c in rev_tr["mom_change"].items() if c is not None)
        rev.append(f"Month-on-month revenue change: {moves}. Overall direction: {rev_tr['direction_first_to_last']}.")
    rev.append(f"Highest revenue month: {rev_tr['highest_month']} ({format_lakhs(rev_tr['values'][rev_tr['highest_month']])}); "
               f"lowest: {rev_tr['lowest_month']} ({format_lakhs(rev_tr['values'][rev_tr['lowest_month']])}).")

    # ---- Expenses
    exp = sections["Expense Trends"]
    for label, key in (("Cost of Sales", "COGS"), ("SG&A", "SGA"), ("R&D", "RD")):
        exp.append(_line_item_sentence(label, key, actual, budget))
    if len(months) > 1:
        cogs_pct = (data["COGS_Actual"] / data["Revenue_Actual"].where(data["Revenue_Actual"] != 0) * 100)
        exp.append(f"Cost of Sales as a share of revenue moved from {format_pct(cogs_pct.iloc[0])} in {first} "
                   f"to {format_pct(cogs_pct.iloc[-1])} in {last}.")
        rev_growth = (data["Revenue_Actual"].iloc[-1] / data["Revenue_Actual"].iloc[0] - 1) * 100 \
            if data["Revenue_Actual"].iloc[0] else float("nan")
        cost_growth = (data["COGS_Actual"].iloc[-1] / data["COGS_Actual"].iloc[0] - 1) * 100 \
            if data["COGS_Actual"].iloc[0] else float("nan")
        if not is_missing(rev_growth) and not is_missing(cost_growth):
            exp.append(f"From {first} to {last}, Cost of Sales changed {format_pct(cost_growth, signed=True)} "
                       f"while revenue changed {format_pct(rev_growth, signed=True)}.")

    # ---- Gross margin
    gm = sections["Gross Margin Analysis"]
    gm.append(f"Gross Margin was {format_pct(actual['Gross_Margin'])} against a budget of "
              f"{format_pct(budget['Gross_Margin'])} "
              f"({format_pp(actual['Gross_Margin'] - budget['Gross_Margin'])}).")
    gm_tr = trends["Gross_Margin"]
    gm.append("Monthly Gross Margin: " + ", ".join(f"{m} {format_pct(v)}" for m, v in gm_tr["values"].items())
              + f". Direction: {gm_tr['direction_first_to_last']}.")
    if gm_tr["direction_first_to_last"] == "decreasing":
        gm.append("Margin compression is visible: cost of sales has been growing faster than revenue "
                  "(see Expense Trends). Possible areas to examine: pricing, delivery/utilisation costs, "
                  "sub-contracting and project mix.")

    # ---- EBITDA
    eb = sections["EBITDA Analysis"]
    eb.append(_line_item_sentence("Total EBITDA", "EBITDA", actual, budget))
    eb.append(f"EBITDA Margin was {format_pct(actual['EBITDA_Margin'])} vs {format_pct(budget['EBITDA_Margin'])} "
              f"budgeted ({format_pp(actual['EBITDA_Margin'] - budget['EBITDA_Margin'])}).")
    eb_tr = trends["EBITDA"]
    eb.append("Monthly EBITDA: " + ", ".join(f"{m} {format_lakhs(v)}" for m, v in eb_tr["values"].items())
              + f". Direction: {eb_tr['direction_first_to_last']}.")
    if abs(bridge["EBITDA_Variance"]) > 1e-9:
        eb.append("EBITDA variance of " + format_signed_lakhs(bridge["EBITDA_Variance"]) + " breaks down as: "
                  f"revenue {format_signed_lakhs(bridge['Revenue_Impact'])}, cost of sales "
                  f"{format_signed_lakhs(bridge['COGS_Impact'])}, SG&A {format_signed_lakhs(bridge['SGA_Impact'])}, "
                  f"R&D {format_signed_lakhs(bridge['RD_Impact'])}.")

    # ---- Variance explanations
    var = sections["Budget Variance Explanations"]
    overall_unfav = table[(table["Month"] == OVERALL_LABEL) & (table["Status"] == UNFAVOURABLE)
                          & (table["Unit"] != "%")]
    if overall_unfav.empty:
        var.append("No amount-based line item is unfavourable to budget for the full period.")
    else:
        for _, r in overall_unfav.reindex(overall_unfav["Variance"].abs().sort_values(ascending=False).index).iterrows():
            var.append(f"{r['Metric']} is unfavourable by {format_lakhs(abs(r['Variance']))} "
                       f"({format_pct(r['Variance_Pct'], signed=True)}) over the period.")
    impacts = {"revenue": bridge["Revenue_Impact"], "cost of sales": bridge["COGS_Impact"],
               "SG&A": bridge["SGA_Impact"], "R&D": bridge["RD_Impact"]}
    worst = min(impacts, key=impacts.get)
    if impacts[worst] < 0:
        var.append(f"The largest negative driver of the EBITDA variance is {worst} "
                   f"({format_signed_lakhs(impacts[worst])}).")
    monthly_ebitda = data[data["EBITDA_Actual"] < data["EBITDA_Budget"]]["Month"].tolist()
    if monthly_ebitda:
        var.append("EBITDA was below budget in: " + ", ".join(monthly_ebitda) + ".")

    # ---- Risks
    risks = sections["Potential Financial Risks"]
    if actual["Revenue"] < budget["Revenue"]:
        risks.append("Revenue is behind budget; if the gap persists, full-period targets may be missed.")
    if gm_tr["direction_first_to_last"] == "decreasing":
        drop = gm_tr["values"][last] - gm_tr["values"][first]
        risks.append(f"Gross Margin declined by {abs(drop):.1f} percentage points between {first} and {last} "
                     "- margin erosion risk.")
    if eb_tr["direction_first_to_last"] == "decreasing":
        risks.append("EBITDA is trending down over the period, reducing profitability headroom.")
    if budget["EBITDA"] and (actual["EBITDA"] - budget["EBITDA"]) / abs(budget["EBITDA"]) < -0.10:
        risks.append("EBITDA is more than 10% below budget - a significant shortfall.")
    if forecast is not None:
        fc = forecast.forecast
        if fc["EBITDA_Margin"].iloc[-1] < actual["EBITDA_Margin"] - 0.5:   # ignore tiny differences
            risks.append(f"The {forecast.method_label} forecast shows EBITDA margin at "
                         f"{format_pct(fc['EBITDA_Margin'].iloc[-1])} by {fc['Month'].iloc[-1]}, below the "
                         f"historical {format_pct(actual['EBITDA_Margin'])} (an estimate, not a certainty).")
        risks.append(FORECAST_DISCLAIMER)
    if len(months) < 6:
        risks.append(f"Only {len(months)} months of data are available, so trends and forecasts have low reliability.")
    if is_simulated:
        risks.append("The data in use is SIMULATED and must not be treated as real company results.")
    if not risks:
        risks.append("No major risk flags were triggered by the automated checks.")

    # ---- Attention
    att = sections["Areas Requiring Management Attention"]
    if actual["Gross_Margin"] < budget["Gross_Margin"]:
        att.append("Gross Margin is below budget - review cost of sales drivers.")
    if actual["Revenue"] < budget["Revenue"]:
        att.append("Review the revenue shortfall (volume, pricing, timing of billing, pipeline conversion).")
    for _, r in overall_unfav.iterrows():
        if r["Metric_Key"] in ("SGA", "RD", "COGS"):
            att.append(f"{r['Metric']} exceeded budget by {format_lakhs(r['Variance'])}.")
    if not att:
        att.append("Performance is in line with budget; continue to monitor monthly.")

    # ---- Questions
    q = sections["Suggested Questions for Further Investigation"]
    cogs_over = data.assign(over=data["COGS_Actual"] - data["COGS_Budget"]).sort_values("over", ascending=False)
    if cogs_over["over"].iloc[0] > 0:
        q.append(f"What drove cost of sales above budget in {cogs_over['Month'].iloc[0]} "
                 f"({format_signed_lakhs(cogs_over['over'].iloc[0])})?")
    if actual["Revenue"] < budget["Revenue"]:
        q.append("Is the revenue shortfall caused by volume, pricing, delayed project starts, or billing timing?")
    q.append("Which projects or clients have the lowest gross margin, and why?")
    q.append("Are SG&A increases one-off or recurring?")
    q.append("What corrective actions could close the EBITDA gap to budget, and how quickly?")
    return sections


def sections_to_markdown(sections: dict[str, list[str]]) -> str:
    lines: list[str] = []
    for name in SECTION_ORDER:
        if name in sections:
            lines.append(f"### {name}")
            lines.extend(f"- {item}" for item in sections[name])
            lines.append("")
    return "\n".join(lines).strip()


def get_rule_based_result(df: pd.DataFrame, forecast: Optional[ForecastResult] = None,
                          company_name: str = "", is_simulated: bool = True,
                          notice: Optional[str] = None) -> InsightsResult:
    sections = generate_rule_based_insights(df, forecast, company_name, is_simulated)
    return InsightsResult(sections_to_markdown(sections), "Rule-based", notice)


# ---------------------------------------------------------------- AI insights
INSIGHTS_SYSTEM_PROMPT = """You are a senior FP&A analyst writing for a finance leadership team.
STRICT RULES:
- Use ONLY the numbers in the JSON facts provided. Never invent figures, and never do new calculations.
  If something is not in the facts, say it is not available.
- Amounts are in INR Lakhs (write them like "₹54.50 L"). Margin variances are in percentage points.
- Describe what the numbers show. Where you mention possible causes, label them clearly as
  "possible reasons to investigate", not as facts.
- Forecasts are estimates, not guarantees - say so when you mention them.
- If data_is_simulated is true, mention once that the data is simulated.
- Do not use tables. Use short bullet points ("- ").
Write the answer in Markdown using EXACTLY these level-3 headings, in this order:
""" + "\n".join(f"### {s}" for s in SECTION_ORDER)


def generate_ai_insights(facts: dict, agent, df: pd.DataFrame, forecast: Optional[ForecastResult],
                         company_name: str = "", is_simulated: bool = True) -> InsightsResult:
    """AI-written insights, with automatic fallback to rule-based insights."""
    fallback = lambda note: get_rule_based_result(df, forecast, company_name, is_simulated, note)  # noqa: E731
    if agent is None or not agent.is_available:
        reason = agent.unavailable_reason if agent is not None else "AI agent not available."
        return fallback(f"{reason} Showing built-in rule-based insights instead.")
    try:
        user_prompt = ("Here are the financial facts (JSON). Write the management insights.\n\n"
                       + json.dumps(facts, indent=1, default=str))
        text = agent.complete(INSIGHTS_SYSTEM_PROMPT, user_prompt)
    except Exception as exc:  # agent returns friendly messages, but never let the UI crash
        return fallback(f"The AI service could not be used ({exc}). Showing rule-based insights instead.")
    if not text or "###" not in text:
        return fallback("The AI response was empty or in an unexpected format. "
                        "Showing rule-based insights instead.")
    return InsightsResult(text.strip(), "AI (Claude)")
