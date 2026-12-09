"""Dashboard page and the KPI-card builder shared with the Financial Analysis page."""
from __future__ import annotations

from typing import Iterable, Optional

import pandas as pd
import streamlit as st

from components import charts
from components.ui_components import (
    page_header, render_kpi_grid, show_plotly, show_table, simulated_banner,
)
from modules.financial_calculations import (
    METRICS, calculate_kpis, get_monthly_performance, get_period_text,
)
from modules.forecasting import ForecastError, generate_forecast
from modules.variance_analysis import FAVOURABLE, UNFAVOURABLE, calculate_variance
from utils.helpers import format_lakhs, format_pct, format_pp, format_signed_lakhs, is_missing

_KPI_ORDER = [("Revenue", "Total Revenue"), ("COGS", "Cost of Sales"), ("Gross_Profit", "Gross Profit"),
              ("Gross_Margin", "Gross Margin %"), ("SGA", "SG&A Expenses"), ("RD", "R&D Expenses"),
              ("EBITDA", "EBITDA"), ("EBITDA_Margin", "EBITDA Margin %"), ("Net_Profit", "Net Profit")]


def build_kpi_cards(df: pd.DataFrame, months: Optional[Iterable[str]] = None) -> list[dict]:
    """KPI cards (value + comparison with budget) for the chosen months."""
    actual = calculate_kpis(df, "Actual", months)
    budget = calculate_kpis(df, "Budget", months)
    cards = []
    for key, label in _KPI_ORDER:
        metric = METRICS[key]
        if actual[key] is None:
            cards.append({"label": label, "value": "N/A",
                          "delta": "Needs depreciation, interest & tax data", "tone": "neutral"})
            continue
        result = calculate_variance(budget[key], actual[key], metric.kind)
        if metric.unit == "pct":
            value, diff = format_pct(actual[key]), format_pp(result["variance"])
        else:
            value = format_lakhs(actual[key])
            diff = format_signed_lakhs(result["variance"])
            if not is_missing(result["variance_pct"]):
                diff += f" ({result['variance_pct']:+.1f}%)"
        tone = {FAVOURABLE: "good", UNFAVOURABLE: "bad"}.get(result["status"], "neutral")
        arrow = {"good": "▲", "bad": "▼"}.get(tone, "●")
        cards.append({"label": label, "value": value, "delta": f"{arrow} {diff} vs budget", "tone": tone})
    return cards


def render_dashboard(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header(f"{company_name or 'Company'} - Financial Dashboard",
                f"Reporting period: {get_period_text(df)}  |  ₹ Lakhs")
    simulated_banner(is_simulated, company_name)

    render_kpi_grid(build_kpi_cards(df), per_row=3)

    # ---- plain-English performance summary
    actual, budget = calculate_kpis(df, "Actual"), calculate_kpis(df, "Budget")
    st.subheader("Financial performance summary")
    rev_var = actual["Revenue"] - budget["Revenue"]
    eb_var = actual["EBITDA"] - budget["EBITDA"]
    st.markdown(
        f"- **Revenue** is {format_lakhs(actual['Revenue'])}, {format_lakhs(abs(rev_var))} "
        f"{'above' if rev_var >= 0 else 'below'} budget.\n"
        f"- **Gross margin** is {format_pct(actual['Gross_Margin'])} vs {format_pct(budget['Gross_Margin'])} budgeted.\n"
        f"- **EBITDA** is {format_lakhs(actual['EBITDA'])}, {format_lakhs(abs(eb_var))} "
        f"{'above' if eb_var >= 0 else 'below'} budget (margin {format_pct(actual['EBITDA_Margin'])}).")

    # ---- charts
    left, right = st.columns(2)
    with left:
        show_plotly(charts.trend_line(df, "Revenue", "Revenue trend (Actual vs Budget)"))
    with right:
        show_plotly(charts.expense_trend(df))
    left, right = st.columns(2)
    with left:
        show_plotly(charts.budget_vs_actual_bar(df, "Gross_Profit", "Gross Profit trend"))
    with right:
        show_plotly(charts.trend_line(df, "Gross_Margin", "Gross Margin % trend"))
    left, right = st.columns(2)
    with left:
        show_plotly(charts.trend_line(df, "EBITDA", "EBITDA trend"))
    with right:
        try:
            show_plotly(charts.forecast_chart(generate_forecast(df), "Revenue", df))
        except ForecastError as exc:
            st.info(f"Forecast chart unavailable: {exc}")

    # ---- monthly comparison table
    st.subheader("Monthly financial comparison")
    table = get_monthly_performance(df)
    view = pd.DataFrame({
        "Month": table["Month"],
        "Revenue (Bud)": table["Revenue_Budget"], "Revenue (Act)": table["Revenue_Actual"],
        "Gross Profit (Act)": table["Gross_Profit_Actual"], "GM % (Act)": table["Gross_Margin_Actual"],
        "EBITDA (Bud)": table["EBITDA_Budget"], "EBITDA (Act)": table["EBITDA_Actual"],
        "EBITDA % (Act)": table["EBITDA_Margin_Actual"],
    })
    show_table(view)
