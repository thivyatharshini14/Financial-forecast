"""
Transparent baseline forecasting (default: the next 3 months).

Only four line items are forecast directly: Revenue, Cost of Sales, SG&A and R&D.
Gross Profit, Gross Margin, EBITDA and EBITDA Margin are then DERIVED with the same
formulas used everywhere else, so forecasts are always internally consistent.

Methods are registered in FORECAST_METHODS. To add a new method, write a function
`my_method(history, periods) -> (predictions, assumption_notes)` and add one entry to the registry.

IMPORTANT: these are simple statistical baselines, not guarantees. With only a few months of
history they are indicative at best.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from utils.helpers import month_label, safe_divide_series

BASE_KEYS = ["Revenue", "COGS", "SGA", "RD"]
_HISTORY_COLUMNS = {"Revenue": "Revenue_Actual", "COGS": "COGS_Actual", "SGA": "SGA_Actual", "RD": "RD_Actual"}
MAX_MONTHLY_GROWTH = 0.15      # driver-based method caps assumed growth at +/-15% per month
FORECAST_DISCLAIMER = ("Forecasts are simple statistical estimates based on past data. They are not "
                       "guarantees and may differ materially from future results.")


class ForecastError(Exception):
    """Raised when a forecast cannot be produced (with a user-friendly message)."""


@dataclass
class ForecastResult:
    method: str
    method_label: str
    history: pd.DataFrame            # actuals used for the forecast (Type = "Actual")
    forecast: pd.DataFrame           # forecast months (Type = "Forecast")
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ForecastMethod:
    label: str
    description: str
    func: Callable


# ---------------------------------------------------------------- helpers
def add_derived_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    """Gross Profit, Gross Margin %, EBITDA, EBITDA Margin % from Revenue/COGS/SGA/RD."""
    out = frame.copy()
    out["Gross_Profit"] = out["Revenue"] - out["COGS"]
    out["Gross_Margin"] = safe_divide_series(out["Gross_Profit"], out["Revenue"]) * 100
    out["EBITDA"] = out["Gross_Profit"] - out["SGA"] - out["RD"]
    out["EBITDA_Margin"] = safe_divide_series(out["EBITDA"], out["Revenue"]) * 100
    return out


def _build_history(df: pd.DataFrame, lookback_months: int | None) -> pd.DataFrame:
    data = df.sort_values("Month_Date")
    if lookback_months:
        data = data.tail(int(lookback_months))
    hist = pd.DataFrame({"Month": data["Month"].tolist(), "Month_Date": data["Month_Date"].tolist()})
    for key, column in _HISTORY_COLUMNS.items():
        hist[key] = data[column].astype(float).tolist()
    hist = add_derived_metrics(hist)
    hist["Type"] = "Actual"
    return hist


# ---------------------------------------------------------------- methods
def _moving_average(hist: pd.DataFrame, periods: int):
    window = min(3, len(hist))
    predictions = {}
    for key in BASE_KEYS:
        series = [float(v) for v in hist[key]]
        future = []
        for _ in range(periods):
            nxt = float(np.mean(series[-window:]))
            future.append(nxt)
            series.append(nxt)           # forecast months feed into later averages
        predictions[key] = np.array(future)
    notes = [
        f"Each forecast month is the average of the previous {window} month(s); forecast months "
        "roll into the next average.",
        "Moving averages ignore growth and seasonality, so the forecast tends to be flat.",
    ]
    return predictions, notes


def _linear_trend(hist: pd.DataFrame, periods: int):
    n = len(hist)
    x = np.arange(n)
    future_x = np.arange(n, n + periods)
    predictions, slopes = {}, {}
    for key in BASE_KEYS:
        y = hist[key].to_numpy(dtype=float)
        if n >= 2:
            slope, intercept = np.polyfit(x, y, 1)
        else:
            slope, intercept = 0.0, float(y[0])
        predictions[key] = intercept + slope * future_x
        slopes[key] = float(slope)
    notes = [
        f"A straight line is fitted (least squares) to the last {n} month(s) of each line item and "
        f"extended {periods} month(s) forward.",
        f"Fitted monthly change: Revenue {slopes['Revenue']:+.2f}, Cost of Sales {slopes['COGS']:+.2f}, "
        f"SG&A {slopes['SGA']:+.2f}, R&D {slopes['RD']:+.2f} (₹ Lakhs per month).",
        "Straight-line trends assume past growth continues unchanged.",
    ]
    return predictions, notes


def _driver_based(hist: pd.DataFrame, periods: int):
    revenue = hist["Revenue"].to_numpy(dtype=float)
    total_revenue = float(revenue.sum())
    if total_revenue <= 0:
        raise ForecastError("Revenue history is zero, so cost ratios cannot be derived for a "
                            "driver-based forecast. Try the moving-average method instead.")
    growth = 0.0
    if len(revenue) >= 2:
        previous, current = revenue[:-1], revenue[1:]
        valid = previous > 0
        if valid.any():
            growth = float(np.mean(current[valid] / previous[valid] - 1))
    capped = float(np.clip(growth, -MAX_MONTHLY_GROWTH, MAX_MONTHLY_GROWTH))
    future_revenue = revenue[-1] * (1 + capped) ** np.arange(1, periods + 1)
    ratios = {key: float(hist[key].sum()) / total_revenue for key in ("COGS", "SGA", "RD")}
    predictions = {"Revenue": future_revenue}
    for key, ratio in ratios.items():
        predictions[key] = future_revenue * ratio
    notes = [
        f"Revenue grows by {capped * 100:.2f}% per month (average historical month-on-month growth"
        + (", limited to ±15%)." if capped != growth else ")."),
        f"Cost of Sales = {ratios['COGS'] * 100:.1f}% of revenue (historical average).",
        f"SG&A = {ratios['SGA'] * 100:.1f}% of revenue (historical average).",
        f"R&D = {ratios['RD'] * 100:.1f}% of revenue (historical average).",
        "Costs are assumed to move in proportion to revenue, so margins stay near historical averages.",
    ]
    return predictions, notes


FORECAST_METHODS: dict[str, ForecastMethod] = {
    "driver_based": ForecastMethod(
        "Driver-based (growth + cost ratios)",
        "Revenue follows its average monthly growth; costs are a fixed % of revenue.", _driver_based),
    "linear_trend": ForecastMethod(
        "Linear trend",
        "Extends the straight-line trend of each line item.", _linear_trend),
    "moving_average": ForecastMethod(
        "Moving average",
        "Uses the average of the last (up to) 3 months.", _moving_average),
}


# ---------------------------------------------------------------- public API
def generate_forecast(df: pd.DataFrame, method: str = "driver_based", periods: int = 3,
                      lookback_months: int | None = 6) -> ForecastResult:
    """Forecast the next `periods` months from the actuals in `df`."""
    if df is None or len(df) == 0:
        raise ForecastError("No financial data is loaded, so a forecast cannot be produced.")
    if method not in FORECAST_METHODS:
        raise ForecastError(f"Unknown forecasting method '{method}'. Choose from: "
                            + ", ".join(FORECAST_METHODS))
    if not isinstance(periods, (int, np.integer)) or not 1 <= int(periods) <= 12:
        raise ForecastError("The number of forecast months must be a whole number between 1 and 12.")

    hist = _build_history(df, lookback_months)
    n = len(hist)
    warnings: list[str] = []
    if n == 1:
        warnings.append("Only 1 month of history is available, so the forecast simply repeats that "
                        "month. Treat it as a placeholder, not an estimate.")
    elif n < 3:
        warnings.append(f"Only {n} months of history are available - the forecast is very rough.")
    elif n < 6:
        warnings.append(f"The forecast is based on only {n} months of history. Treat it as indicative; "
                        "more history gives more reliable estimates.")
    warnings.append(FORECAST_DISCLAIMER)

    spec = FORECAST_METHODS[method]
    predictions, notes = spec.func(hist, int(periods))

    last_date = pd.Timestamp(hist["Month_Date"].iloc[-1])
    dates = [last_date + pd.DateOffset(months=i) for i in range(1, int(periods) + 1)]
    forecast = pd.DataFrame({"Month": [month_label(d) for d in dates], "Month_Date": dates})
    clipped = False
    for key in BASE_KEYS:
        values = np.asarray(predictions[key], dtype=float)
        if (values < 0).any():
            clipped = True
        forecast[key] = np.maximum(values, 0.0)       # revenue and costs cannot be negative
    if clipped:
        warnings.append("Some projected values were below zero and were set to zero.")
    forecast = add_derived_metrics(forecast)
    forecast["Type"] = "Forecast"

    assumptions = [f"Method: {spec.label}. {spec.description}",
                   f"History used: {n} month(s), {hist['Month'].iloc[0]} to {hist['Month'].iloc[-1]} (actuals only).",
                   *notes,
                   "Gross Profit, Gross Margin, EBITDA and EBITDA Margin are derived from the forecast "
                   "Revenue, Cost of Sales, SG&A and R&D using the standard formulas."]
    return ForecastResult(method, spec.label, hist, forecast, assumptions, warnings)


def combine_history_and_forecast(result: ForecastResult) -> pd.DataFrame:
    """Actual and forecast rows in one table (Type column tells them apart)."""
    return pd.concat([result.history, result.forecast], ignore_index=True)
