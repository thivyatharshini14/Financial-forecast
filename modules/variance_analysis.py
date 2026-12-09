"""
Budget vs Actual variance analysis.

    Variance   = Actual - Budget
    Variance % = (Actual - Budget) / |Budget| * 100
                 (|Budget| keeps the sign meaningful if a budget is negative; identical to the
                  textbook formula for normal positive budgets)

Favourable / Unfavourable:
    revenue & profit metrics : Actual above Budget is FAVOURABLE
    expense metrics          : Actual above Budget is UNFAVOURABLE
    margin metrics (%)       : higher than budget is FAVOURABLE; variance is shown in percentage points
Zero budgets never cause a division error: Variance % is shown as N/A instead.
"""
from __future__ import annotations

from typing import Iterable, Optional, Union

import pandas as pd

from modules.financial_calculations import (
    METRICS, add_calculated_columns, available_metric_keys, calculate_kpis, metric_column,
)
from utils.helpers import is_missing, safe_divide

FAVOURABLE = "Favourable"
UNFAVOURABLE = "Unfavourable"
ON_BUDGET = "On Budget"
NOT_AVAILABLE = "Not available"
OVERALL_LABEL = "Overall"
_TOLERANCE = 1e-9


def classify_variance(variance: Optional[float], kind: str) -> str:
    """Decide Favourable / Unfavourable from the variance and the metric kind."""
    if is_missing(variance):
        return NOT_AVAILABLE
    if abs(variance) < _TOLERANCE:
        return ON_BUDGET
    higher_is_good = kind in ("revenue", "profit", "margin")
    if variance > 0:
        return FAVOURABLE if higher_is_good else UNFAVOURABLE
    return UNFAVOURABLE if higher_is_good else FAVOURABLE


def calculate_variance(budget: Optional[float], actual: Optional[float], kind: str) -> dict:
    """Variance, variance % and status for one budget/actual pair."""
    if is_missing(budget) or is_missing(actual):
        return {"variance": float("nan"), "variance_pct": float("nan"),
                "status": NOT_AVAILABLE, "note": "Budget or actual value is missing."}
    variance = float(actual) - float(budget)
    note = ""
    if kind == "margin":
        variance_pct = float("nan")           # margins are compared in percentage points instead
        note = "Variance is in percentage points (pp)."
    elif float(budget) == 0:
        variance_pct = float("nan")
        note = "Budget is zero, so % variance cannot be calculated."
    else:
        variance_pct = safe_divide(variance, abs(float(budget))) * 100
    return {"variance": variance, "variance_pct": variance_pct,
            "status": classify_variance(variance, kind), "note": note}


def _row(month: str, key: str, budget: Optional[float], actual: Optional[float]) -> dict:
    metric = METRICS[key]
    result = calculate_variance(budget, actual, metric.kind)
    return {
        "Month": month,
        "Metric": metric.label,
        "Metric_Key": key,
        "Unit": "%" if metric.unit == "pct" else "₹ Lakhs",
        "Budget": budget,
        "Actual": actual,
        "Variance": result["variance"],
        "Variance_Pct": result["variance_pct"],
        "Status": result["status"],
        "Note": result["note"],
    }


def build_variance_table(df: pd.DataFrame,
                         months: Union[None, str, Iterable[str]] = None,
                         metric_keys: Optional[list[str]] = None,
                         include_overall: bool = True) -> pd.DataFrame:
    """
    One row per (month, metric), followed by 'Overall' rows for the selected months.
    Overall amounts are totals; overall margins are recalculated from the totals.
    """
    if isinstance(months, str):
        months = [months]
    months = list(months) if months else None
    keys = metric_keys or available_metric_keys(df)

    data = add_calculated_columns(df)
    if months:
        data = data[data["Month"].isin(months)]
    data = data.sort_values("Month_Date")

    rows: list[dict] = []
    for _, record in data.iterrows():
        for key in keys:
            rows.append(_row(record["Month"], key,
                             record[metric_column(key, "Budget")], record[metric_column(key, "Actual")]))
    if include_overall and not data.empty:
        budget_kpis = calculate_kpis(df, "Budget", months)
        actual_kpis = calculate_kpis(df, "Actual", months)
        for key in keys:
            rows.append(_row(OVERALL_LABEL, key, budget_kpis.get(key), actual_kpis.get(key)))
    columns = ["Month", "Metric", "Metric_Key", "Unit", "Budget", "Actual",
               "Variance", "Variance_Pct", "Status", "Note"]
    return pd.DataFrame(rows, columns=columns)


def get_unfavourable_items(table: pd.DataFrame, overall_only: bool = False) -> pd.DataFrame:
    """Rows of a variance table whose status is Unfavourable (largest absolute variance first)."""
    subset = table[table["Status"] == UNFAVOURABLE]
    if overall_only:
        subset = subset[subset["Month"] == OVERALL_LABEL]
    return subset.reindex(subset["Variance"].abs().sort_values(ascending=False).index)


def ebitda_variance_bridge(df: pd.DataFrame,
                           months: Union[None, str, Iterable[str]] = None) -> dict[str, float]:
    """
    Explains the EBITDA variance by line item (all in ₹ Lakhs):
        EBITDA variance = Revenue variance - COGS variance - SG&A variance - R&D variance
    A positive impact helps EBITDA; a negative impact hurts it. The pieces add up exactly.
    """
    budget = calculate_kpis(df, "Budget", months)
    actual = calculate_kpis(df, "Actual", months)
    impacts = {
        "Revenue": actual["Revenue"] - budget["Revenue"],
        "COGS": 0.0 - (actual["COGS"] - budget["COGS"]),
        "SGA": 0.0 - (actual["SGA"] - budget["SGA"]),
        "RD": 0.0 - (actual["RD"] - budget["RD"]),
    }
    return {
        "Budget_EBITDA": budget["EBITDA"],
        "Actual_EBITDA": actual["EBITDA"],
        "EBITDA_Variance": actual["EBITDA"] - budget["EBITDA"],
        "Revenue_Impact": impacts["Revenue"],
        "COGS_Impact": impacts["COGS"],
        "SGA_Impact": impacts["SGA"],
        "RD_Impact": impacts["RD"],
    }
