"""
Core financial calculations. These Python functions are the SOURCE OF TRUTH for
every number shown in the app, in reports, and given to the AI assistant.

Formulas (as specified for the project):
    Gross Profit      = Revenue - Cost of Sales (COGS)
    Gross Margin %    = Gross Profit / Revenue * 100
    EBITDA            = Gross Profit - SG&A - R&D
    EBITDA Margin %   = EBITDA / Revenue * 100
    Net Profit        = EBITDA - Depreciation - Interest - Tax   (only if those columns exist)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Union

import pandas as pd

from utils.helpers import is_missing, safe_divide, safe_divide_series

BASES = ("Budget", "Actual")


@dataclass(frozen=True)
class Metric:
    key: str      # used in column names, e.g. "Revenue" -> "Revenue_Actual"
    label: str    # shown to people
    kind: str     # "revenue", "expense", "profit" or "margin" -> decides what is favourable
    unit: str     # "lakhs" or "pct"


METRICS: dict[str, Metric] = {m.key: m for m in [
    Metric("Revenue", "Revenue", "revenue", "lakhs"),
    Metric("COGS", "Cost of Sales", "expense", "lakhs"),
    Metric("Gross_Profit", "Gross Profit", "profit", "lakhs"),
    Metric("Gross_Margin", "Gross Margin %", "margin", "pct"),
    Metric("SGA", "SG&A Expenses", "expense", "lakhs"),
    Metric("RD", "R&D Expenses", "expense", "lakhs"),
    Metric("EBITDA", "EBITDA", "profit", "lakhs"),
    Metric("EBITDA_Margin", "EBITDA Margin %", "margin", "pct"),
    Metric("Net_Profit", "Net Profit", "profit", "lakhs"),
]}

CORE_METRIC_KEYS = [k for k in METRICS if k != "Net_Profit"]
NET_PROFIT_UNAVAILABLE_NOTE = (
    "Net Profit cannot be calculated because the uploaded data has no Depreciation, Interest and "
    "Tax columns. Add Depreciation_Actual, Interest_Actual and Tax_Actual (and the _Budget versions) "
    "to enable it.")


def metric_column(key: str, basis: str) -> str:
    return f"{key}_{basis}"


def available_metric_keys(df: pd.DataFrame) -> list[str]:
    """Core metrics, plus Net Profit when it can be calculated from the data."""
    keys = list(CORE_METRIC_KEYS)
    data = add_calculated_columns(df)
    if "Net_Profit_Actual" in data.columns and "Net_Profit_Budget" in data.columns:
        keys.append("Net_Profit")
    return keys


# ---------------------------------------------------------------- row-level metrics
def add_calculated_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of df with Gross Profit, margins, EBITDA (and Net Profit if possible) added."""
    out = df.copy()
    for basis in BASES:
        revenue = out[f"Revenue_{basis}"]
        gross_profit = revenue - out[f"COGS_{basis}"]
        ebitda = gross_profit - out[f"SGA_{basis}"] - out[f"RD_{basis}"]
        out[f"Gross_Profit_{basis}"] = gross_profit
        out[f"Gross_Margin_{basis}"] = safe_divide_series(gross_profit, revenue) * 100
        out[f"EBITDA_{basis}"] = ebitda
        out[f"EBITDA_Margin_{basis}"] = safe_divide_series(ebitda, revenue) * 100
        extra = [f"Depreciation_{basis}", f"Interest_{basis}", f"Tax_{basis}"]
        if all(c in out.columns for c in extra):
            out[f"Net_Profit_{basis}"] = ebitda - out[extra[0]] - out[extra[1]] - out[extra[2]]
    return out


def _select_months(df: pd.DataFrame, months: Union[None, str, Iterable[str]]) -> pd.DataFrame:
    if months is None:
        return df
    if isinstance(months, str):
        months = [months]
    months = list(months)
    if not months:
        return df
    return df[df["Month"].isin(months)]


def get_monthly_performance(df: pd.DataFrame, months: Union[None, str, Iterable[str]] = None) -> pd.DataFrame:
    """Month-by-month table with all calculated columns (optionally filtered to some months)."""
    selected = _select_months(df, months)
    return add_calculated_columns(selected).reset_index(drop=True)


# ---------------------------------------------------------------- totals / KPIs
def calculate_kpis(df: pd.DataFrame, basis: str = "Actual",
                   months: Union[None, str, Iterable[str]] = None) -> dict[str, Optional[float]]:
    """
    KPIs for the selected months (all months by default) on a Budget or Actual basis.
    Amounts are summed; margins are recalculated from the summed amounts (NOT averaged).
    Net_Profit is None when the data does not contain the inputs for it.
    """
    if basis not in BASES:
        raise ValueError(f"basis must be one of {BASES}, got '{basis}'")
    data = add_calculated_columns(_select_months(df, months))
    if data.empty:
        raise ValueError("No data available for the selected months.")

    revenue = float(data[f"Revenue_{basis}"].sum())
    cogs = float(data[f"COGS_{basis}"].sum())
    sga = float(data[f"SGA_{basis}"].sum())
    rd = float(data[f"RD_{basis}"].sum())
    gross_profit = revenue - cogs
    ebitda = gross_profit - sga - rd
    net_col = f"Net_Profit_{basis}"
    return {
        "Revenue": revenue,
        "COGS": cogs,
        "Gross_Profit": gross_profit,
        "Gross_Margin": safe_divide(gross_profit, revenue) * 100,
        "SGA": sga,
        "RD": rd,
        "EBITDA": ebitda,
        "EBITDA_Margin": safe_divide(ebitda, revenue) * 100,
        "Net_Profit": float(data[net_col].sum()) if net_col in data.columns else None,
    }


def get_period_text(df: pd.DataFrame) -> str:
    """'Jan 2026 to Mar 2026' (or a single month)."""
    ordered = df.sort_values("Month_Date")["Month"].tolist()
    return ordered[0] if len(ordered) == 1 else f"{ordered[0]} to {ordered[-1]}"


# ---------------------------------------------------------------- trends
def analyze_trends(df: pd.DataFrame, basis: str = "Actual") -> dict[str, dict]:
    """
    For each metric: values by month, month-on-month change, overall direction, best/worst month.
    Lakh metrics use % change; margin metrics use percentage-point (pp) change.
    """
    data = add_calculated_columns(df).sort_values("Month_Date").reset_index(drop=True)
    months = data["Month"].tolist()
    result: dict[str, dict] = {}
    for key in available_metric_keys(df):
        metric = METRICS[key]
        values = data[metric_column(key, basis)].astype(float).tolist()
        changes: list[Optional[float]] = [None]
        for prev, cur in zip(values[:-1], values[1:]):
            if metric.unit == "pct":
                changes.append(None if is_missing(prev) or is_missing(cur) else cur - prev)
            else:
                ratio = safe_divide(cur - prev, abs(prev)) if not is_missing(prev) else float("nan")
                changes.append(None if is_missing(ratio) else ratio * 100)
        if len(values) < 2:
            direction = "insufficient data"
        else:
            delta = values[-1] - values[0]
            direction = "flat" if abs(delta) < 1e-9 else ("increasing" if delta > 0 else "decreasing")
        series = pd.Series(values, index=months)
        result[key] = {
            "label": metric.label,
            "basis": basis,
            "unit": "percent" if metric.unit == "pct" else "INR Lakhs",
            "values": dict(zip(months, values)),
            "mom_change": dict(zip(months, changes)),
            "mom_change_unit": "percentage points" if metric.unit == "pct" else "percent",
            "direction_first_to_last": direction,
            "highest_month": series.idxmax() if len(series) else None,
            "lowest_month": series.idxmin() if len(series) else None,
        }
    return result
