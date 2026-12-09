"""
Plotly chart builders. Colour code used everywhere:
    grey dotted  = Budget
    navy solid   = Actual
    orange dashed= Forecast (estimate)
"""
from __future__ import annotations

from typing import Optional

import pandas as pd
import plotly.graph_objects as go

from modules.financial_calculations import METRICS, add_calculated_columns, metric_column
from modules.forecasting import ForecastResult
from modules.variance_analysis import FAVOURABLE, UNFAVOURABLE

COLORS = {"budget": "#94A3B8", "actual": "#1E3A8A", "forecast": "#F59E0B",
          "good": "#16A34A", "bad": "#DC2626", "neutral": "#64748B"}
EXPENSE_COLORS = {"COGS": "#1E3A8A", "SGA": "#0EA5E9", "RD": "#8B5CF6"}


def _axis_title(key: str) -> str:
    return "Percent (%)" if METRICS[key].unit == "pct" else "₹ Lakhs"


def _style(fig: go.Figure, title: str, y_title: str, height: int = 360) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=16)),
        template="plotly_white", height=height, margin=dict(l=10, r=10, t=60, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        hovermode="x unified", font=dict(family="Inter, Segoe UI, Arial, sans-serif"),
    )
    fig.update_xaxes(type="category")
    fig.update_yaxes(title_text=y_title, gridcolor="#E2E8F0")
    return fig


def _sorted(df: pd.DataFrame) -> pd.DataFrame:
    return add_calculated_columns(df).sort_values("Month_Date").reset_index(drop=True)


# ---------------------------------------------------------------- budget vs actual
def budget_vs_actual_bar(df: pd.DataFrame, key: str, title: Optional[str] = None) -> go.Figure:
    data = _sorted(df)
    fig = go.Figure()
    fig.add_bar(x=data["Month"], y=data[metric_column(key, "Budget")], name="Budget", marker_color=COLORS["budget"])
    fig.add_bar(x=data["Month"], y=data[metric_column(key, "Actual")], name="Actual", marker_color=COLORS["actual"])
    fig.update_layout(barmode="group")
    return _style(fig, title or f"{METRICS[key].label}: Budget vs Actual", _axis_title(key))


def trend_line(df: pd.DataFrame, key: str, title: Optional[str] = None) -> go.Figure:
    """Actual (solid) vs Budget (dotted) over time - works for amounts and margins."""
    data = _sorted(df)
    fig = go.Figure()
    fig.add_scatter(x=data["Month"], y=data[metric_column(key, "Budget")], name="Budget", mode="lines+markers",
                    line=dict(color=COLORS["budget"], dash="dot", width=2))
    fig.add_scatter(x=data["Month"], y=data[metric_column(key, "Actual")], name="Actual", mode="lines+markers",
                    line=dict(color=COLORS["actual"], width=3))
    return _style(fig, title or f"{METRICS[key].label} trend", _axis_title(key))


def expense_trend(df: pd.DataFrame) -> go.Figure:
    """Stacked actual expenses by month with a dotted line for total budgeted expenses."""
    data = _sorted(df)
    fig = go.Figure()
    for key in ("COGS", "SGA", "RD"):
        fig.add_bar(x=data["Month"], y=data[f"{key}_Actual"], name=f"{METRICS[key].label} (Actual)",
                    marker_color=EXPENSE_COLORS[key])
    budget_total = data["COGS_Budget"] + data["SGA_Budget"] + data["RD_Budget"]
    fig.add_scatter(x=data["Month"], y=budget_total, name="Total expenses (Budget)", mode="lines+markers",
                    line=dict(color=COLORS["budget"], dash="dot", width=2))
    fig.update_layout(barmode="stack")
    return _style(fig, "Expense trend (actual vs total budget)", "₹ Lakhs")


# ---------------------------------------------------------------- variance
def variance_bar(table: pd.DataFrame, title: str = "Variance by month (Actual - Budget)") -> go.Figure:
    """Bars coloured green (favourable) / red (unfavourable). `table` is one metric's monthly rows."""
    rows = table[table["Month"] != "Overall"]
    bar_colors = [COLORS["good"] if s == FAVOURABLE else COLORS["bad"] if s == UNFAVOURABLE else COLORS["neutral"]
                  for s in rows["Status"]]
    fig = go.Figure(go.Bar(x=rows["Month"], y=rows["Variance"], marker_color=bar_colors, name="Variance",
                           text=[f"{v:+.2f}" for v in rows["Variance"]], textposition="outside"))
    fig.update_layout(showlegend=False)
    unit = rows["Unit"].iloc[0] if len(rows) else "₹ Lakhs"
    return _style(fig, title, "Percentage points" if unit == "%" else "₹ Lakhs", height=340)


def ebitda_waterfall(bridge: dict) -> go.Figure:
    """Budget EBITDA -> impact of each line item -> Actual EBITDA."""
    labels = ["Budget EBITDA", "Revenue", "Cost of Sales", "SG&A", "R&D", "Actual EBITDA"]
    values = [bridge["Budget_EBITDA"], bridge["Revenue_Impact"], bridge["COGS_Impact"],
              bridge["SGA_Impact"], bridge["RD_Impact"], bridge["Actual_EBITDA"]]
    fig = go.Figure(go.Waterfall(
        x=labels, y=values, measure=["absolute", "relative", "relative", "relative", "relative", "total"],
        increasing=dict(marker=dict(color=COLORS["good"])), decreasing=dict(marker=dict(color=COLORS["bad"])),
        totals=dict(marker=dict(color=COLORS["actual"])), connector=dict(line=dict(color=COLORS["budget"])),
        text=[f"{v:,.2f}" for v in values], textposition="outside"))
    fig.update_layout(showlegend=False)
    return _style(fig, "EBITDA bridge: Budget to Actual (₹ Lakhs)", "₹ Lakhs", height=380)


# ---------------------------------------------------------------- forecast
def forecast_chart(result: ForecastResult, key: str, budget_df: Optional[pd.DataFrame] = None) -> go.Figure:
    """Actuals (solid navy), budget (dotted grey) and forecast (dashed orange) on one chart."""
    history, forecast = result.history, result.forecast
    fig = go.Figure()
    if budget_df is not None:
        data = _sorted(budget_df)
        data = data[data["Month"].isin(history["Month"])]
        fig.add_scatter(x=data["Month"], y=data[metric_column(key, "Budget")], name="Budget",
                        mode="lines+markers", line=dict(color=COLORS["budget"], dash="dot", width=2))
    fig.add_scatter(x=history["Month"], y=history[key], name="Actual", mode="lines+markers",
                    line=dict(color=COLORS["actual"], width=3))
    # start the forecast line at the last actual point so the two lines connect
    x_fc = [history["Month"].iloc[-1]] + forecast["Month"].tolist()
    y_fc = [history[key].iloc[-1]] + forecast[key].tolist()
    fig.add_scatter(x=x_fc, y=y_fc, name="Forecast (estimate)", mode="lines+markers",
                    line=dict(color=COLORS["forecast"], dash="dash", width=3), marker=dict(symbol="diamond", size=9))
    return _style(fig, f"{METRICS[key].label}: actual, budget and forecast", _axis_title(key))
