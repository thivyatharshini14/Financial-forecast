"""
The financial "tools" the AI agent can call.

Each tool is a plain Python method that works on the uploaded data and returns
JSON-friendly results. The AI model never calculates numbers itself - it asks a tool,
gets the figures back, and only then writes its answer.

The seven tools requested for FinSight AI:
    get_financial_summary, calculate_kpis, perform_variance_analysis, get_monthly_performance,
    generate_forecast, get_financial_trends, generate_management_summary
"""
from __future__ import annotations

import re
from typing import Any, Optional

import pandas as pd

from modules import ai_insights
from modules.financial_calculations import (
    METRICS, NET_PROFIT_UNAVAILABLE_NOTE, analyze_trends, available_metric_keys, calculate_kpis,
    get_monthly_performance, get_period_text,
)
from modules.forecasting import FORECAST_DISCLAIMER, FORECAST_METHODS, generate_forecast
from modules.variance_analysis import build_variance_table
from utils.config import UNIT_DESCRIPTION
from utils.helpers import find_months_in_text, to_jsonable

UNITS_NOTE = f"All amounts are in {UNIT_DESCRIPTION}. Gross Margin and EBITDA Margin are percentages."


class ToolInputError(ValueError):
    """The AI (or user) asked a tool for something the data cannot provide."""


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text).lower().replace("&", ""))


# name variants -> metric key, e.g. "cost of sales" -> "COGS"
_METRIC_ALIASES: dict[str, str] = {}
for _key, _metric in METRICS.items():
    _METRIC_ALIASES[_normalise(_key)] = _key
    _METRIC_ALIASES[_normalise(_metric.label)] = _key
_METRIC_ALIASES.update({
    "costofsales": "COGS", "cogs": "COGS", "sales": "Revenue", "sga": "SGA", "sellinggeneraladmin": "SGA",
    "rd": "RD", "researchdevelopment": "RD", "grossmarginpercent": "Gross_Margin",
    "ebitdamarginpercent": "EBITDA_Margin", "netincome": "Net_Profit",
})


class FinancialToolkit:
    """All tools, bound to one uploaded dataset."""

    def __init__(self, df: pd.DataFrame, company_name: str = "", is_simulated: bool = True):
        self.df = df.sort_values("Month_Date").reset_index(drop=True)
        self.company_name = company_name
        self.is_simulated = is_simulated

    # ------------------------------------------------------------ helpers
    @property
    def month_labels(self) -> list[str]:
        return self.df["Month"].tolist()

    def resolve_month(self, month: Optional[str]) -> Optional[str]:
        """Turn 'march', 'Mar 2026' etc. into a month label that exists in the data."""
        if month is None or str(month).strip() == "":
            return None
        for label in self.month_labels:
            if label.lower() == str(month).strip().lower():
                return label
        found = find_months_in_text(str(month), self.month_labels)
        if len(found) == 1:
            return found[0]
        raise ToolInputError(f"Month '{month}' was not found in the data. "
                             f"Available months: {', '.join(self.month_labels)}.")

    def resolve_metric(self, metric: Optional[str]) -> Optional[str]:
        if metric is None or str(metric).strip() == "":
            return None
        key = _METRIC_ALIASES.get(_normalise(metric))
        if key is None or key not in available_metric_keys(self.df):
            hint = ", ".join(METRICS[k].label for k in available_metric_keys(self.df))
            raise ToolInputError(f"Metric '{metric}' is not available. Available metrics: {hint}.")
        return key

    # ------------------------------------------------------------ the 7 tools
    def get_financial_summary(self) -> dict:
        """Dataset overview + headline actual vs budget figures."""
        actual, budget = calculate_kpis(self.df, "Actual"), calculate_kpis(self.df, "Budget")
        return {
            "company": self.company_name,
            "data_is_simulated": self.is_simulated,
            "period": get_period_text(self.df),
            "months": self.month_labels,
            "units": UNITS_NOTE,
            "headline_actual": actual,
            "headline_budget": budget,
            "net_profit_note": None if actual["Net_Profit"] is not None else NET_PROFIT_UNAVAILABLE_NOTE,
        }

    def calculate_kpis(self, basis: str = "Actual", month: Optional[str] = None) -> dict:
        """KPIs for all months, or one month, on an Actual or Budget basis."""
        basis = str(basis or "Actual").capitalize()
        if basis not in ("Actual", "Budget"):
            raise ToolInputError("basis must be 'Actual' or 'Budget'.")
        label = self.resolve_month(month)
        kpis = calculate_kpis(self.df, basis, label)
        return {"basis": basis, "scope": label or "All months", "units": UNITS_NOTE, "kpis": kpis,
                "net_profit_note": None if kpis["Net_Profit"] is not None else NET_PROFIT_UNAVAILABLE_NOTE}

    def perform_variance_analysis(self, month: Optional[str] = None, metric: Optional[str] = None) -> dict:
        """Budget vs actual variance, optionally for one month and/or one metric."""
        label = self.resolve_month(month)
        key = self.resolve_metric(metric)
        table = build_variance_table(self.df, months=label, metric_keys=[key] if key else None)
        return {
            "scope": label or "All months (monthly rows plus an 'Overall' row)",
            "rules": "Variance = Actual - Budget. Revenue/profit: positive is favourable. "
                     "Expenses: positive is unfavourable. Margin variance is in percentage points.",
            "units": UNITS_NOTE,
            "rows": table.drop(columns=["Metric_Key", "Unit"]),
        }

    def get_monthly_performance(self, month: Optional[str] = None) -> dict:
        """Full monthly table (budget and actual, with gross profit, margins and EBITDA)."""
        label = self.resolve_month(month)
        table = get_monthly_performance(self.df, label).drop(columns=["Month_Date"])
        return {"scope": label or "All months", "units": UNITS_NOTE, "rows": table.round(2)}

    def generate_forecast(self, method: str = "driver_based", periods: int = 3) -> dict:
        """Forecast the next few months. Methods: driver_based, linear_trend, moving_average."""
        method = method if method in FORECAST_METHODS else "driver_based"
        result = generate_forecast(self.df, method=method, periods=int(periods or 3))
        columns = ["Month", "Revenue", "COGS", "Gross_Profit", "Gross_Margin", "SGA", "RD", "EBITDA", "EBITDA_Margin"]
        return {
            "units": UNITS_NOTE,
            "method": result.method_label,
            "forecast_months": result.forecast["Month"].tolist(),
            "forecast": result.forecast[columns].round(2),
            "assumptions": result.assumptions,
            "warnings": result.warnings,
            "disclaimer": FORECAST_DISCLAIMER,
        }

    def get_financial_trends(self) -> dict:
        """Month-on-month changes, direction and best/worst months for every metric (actuals)."""
        return {"units": UNITS_NOTE, "trends": analyze_trends(self.df, "Actual")}

    def generate_management_summary(self) -> dict:
        """Complete fact pack + rule-based observations for a management summary."""
        forecast = generate_forecast(self.df)
        facts = ai_insights.build_management_facts(self.df, forecast, self.company_name, self.is_simulated)
        sections = ai_insights.generate_rule_based_insights(self.df, forecast, self.company_name, self.is_simulated)
        return {"facts": facts, "rule_based_observations": sections}

    # ------------------------------------------------------------ dispatcher
    def run_tool(self, name: str, arguments: Optional[dict] = None) -> Any:
        """Run a tool by name. Errors are returned as {'error': ...} so the AI can explain them."""
        arguments = arguments or {}
        tools = {
            "get_financial_summary": self.get_financial_summary,
            "calculate_kpis": self.calculate_kpis,
            "perform_variance_analysis": self.perform_variance_analysis,
            "get_monthly_performance": self.get_monthly_performance,
            "generate_forecast": self.generate_forecast,
            "get_financial_trends": self.get_financial_trends,
            "generate_management_summary": self.generate_management_summary,
        }
        if name not in tools:
            return {"error": f"Unknown tool '{name}'. Available tools: {', '.join(tools)}."}
        allowed = {
            "calculate_kpis": {"basis", "month"},
            "perform_variance_analysis": {"month", "metric"},
            "get_monthly_performance": {"month"},
            "generate_forecast": {"method", "periods"},
        }.get(name, set())
        clean_args = {k: v for k, v in arguments.items() if k in allowed}   # ignore unexpected arguments
        try:
            return to_jsonable(tools[name](**clean_args))
        except ToolInputError as exc:
            return {"error": str(exc)}
        except Exception as exc:
            return {"error": f"The tool '{name}' could not complete: {exc}"}


# ---------------------------------------------------------------- tool schemas for the Claude API
_MONTH_PROP = {"type": "string", "description": "Optional month, e.g. 'Mar 2026' or 'March'. Omit for all months."}

TOOL_DEFINITIONS: list[dict] = [
    {"name": "get_financial_summary",
     "description": "Overview of the uploaded dataset (company, period, months, units) with headline "
                    "actual and budget KPIs. Use for general questions about overall performance.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "calculate_kpis",
     "description": "Revenue, cost of sales, gross profit, gross margin %, SG&A, R&D, EBITDA, EBITDA margin % "
                    "and net profit (if available) for all months or one month.",
     "input_schema": {"type": "object", "properties": {
         "basis": {"type": "string", "enum": ["Actual", "Budget"], "description": "Defaults to Actual."},
         "month": _MONTH_PROP}}},
    {"name": "perform_variance_analysis",
     "description": "Budget vs actual variance (amount, %, favourable/unfavourable) by month and overall. "
                    "Use for questions about budget, overspending, shortfalls, or why a metric missed target.",
     "input_schema": {"type": "object", "properties": {
         "month": _MONTH_PROP,
         "metric": {"type": "string", "description": "Optional metric, e.g. Revenue, Cost of Sales, "
                                                     "Gross Margin, SG&A, R&D, EBITDA, EBITDA Margin."}}}},
    {"name": "get_monthly_performance",
     "description": "Monthly table of budget and actual figures including gross profit, margins and EBITDA. "
                    "Use for questions about a specific month's numbers.",
     "input_schema": {"type": "object", "properties": {"month": _MONTH_PROP}}},
    {"name": "generate_forecast",
     "description": "Forecast of revenue, cost of sales, gross profit, gross margin, SG&A, R&D and EBITDA for the "
                    "next months, with assumptions. Use for any question about future / forecasted figures.",
     "input_schema": {"type": "object", "properties": {
         "method": {"type": "string", "enum": list(FORECAST_METHODS), "description": "Defaults to driver_based."},
         "periods": {"type": "integer", "minimum": 1, "maximum": 12, "description": "Months ahead. Default 3."}}}},
    {"name": "get_financial_trends",
     "description": "Month-on-month changes, overall direction, and highest/lowest months for every metric. "
                    "Use for questions about trends, best/worst months, or why a margin increased/decreased.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "generate_management_summary",
     "description": "Complete fact pack (KPIs, variances, EBITDA bridge, trends, forecast) plus rule-based "
                    "observations. Use for risks, management summaries, or broad 'how are we doing' questions.",
     "input_schema": {"type": "object", "properties": {}}},
]
