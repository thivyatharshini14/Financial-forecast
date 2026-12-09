"""Module 2: Financial Analysis (filters, KPIs, trends, monthly comparisons)."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts
from components.dashboard import build_kpi_cards
from components.ui_components import page_header, render_kpi_grid, show_plotly, show_table, simulated_banner
from modules.financial_calculations import METRICS, analyze_trends, get_monthly_performance


def render(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header("Financial Analysis", "KPIs, trends and monthly comparisons")
    simulated_banner(is_simulated, company_name)

    months = df["Month"].tolist()
    selected = st.multiselect("Months to include", months, default=months)
    if not selected:
        st.info("Select at least one month.")
        return
    subset = df[df["Month"].isin(selected)]

    st.subheader("Key performance indicators (selected months)")
    render_kpi_grid(build_kpi_cards(df, selected), per_row=3)

    tabs = st.tabs(["Revenue", "Expenses", "Gross Profit & Margin", "EBITDA", "Budget vs Actual"])
    with tabs[0]:
        show_plotly(charts.trend_line(subset, "Revenue", "Revenue trend"))
    with tabs[1]:
        show_plotly(charts.expense_trend(subset))
    with tabs[2]:
        left, right = st.columns(2)
        with left:
            show_plotly(charts.budget_vs_actual_bar(subset, "Gross_Profit", "Gross Profit"))
        with right:
            show_plotly(charts.trend_line(subset, "Gross_Margin", "Gross Margin %"))
    with tabs[3]:
        left, right = st.columns(2)
        with left:
            show_plotly(charts.trend_line(subset, "EBITDA", "EBITDA"))
        with right:
            show_plotly(charts.trend_line(subset, "EBITDA_Margin", "EBITDA Margin %"))
    with tabs[4]:
        options = ["Revenue", "COGS", "SGA", "RD", "Gross_Profit", "EBITDA"]
        key = st.selectbox("Metric", options, format_func=lambda k: METRICS[k].label)
        show_plotly(charts.budget_vs_actual_bar(subset, key))

    st.subheader("Monthly financial table")
    basis = st.radio("Show", ["Actual", "Budget"], horizontal=True)
    table = get_monthly_performance(df, selected)
    view = pd.DataFrame({"Month": table["Month"]})
    for key, label in (("Revenue", "Revenue"), ("COGS", "Cost of Sales"), ("Gross_Profit", "Gross Profit"),
                       ("Gross_Margin", "Gross Margin %"), ("SGA", "SG&A"), ("RD", "R&D"),
                       ("EBITDA", "EBITDA"), ("EBITDA_Margin", "EBITDA Margin %")):
        view[label] = table[f"{key}_{basis}"]
    show_table(view)
    st.caption("Gross Profit = Revenue - Cost of Sales; EBITDA = Gross Profit - SG&A - R&D; margins are % of revenue.")

    st.subheader("Month-on-month changes (actuals)")
    trends = analyze_trends(df, "Actual")
    rows = []
    for key in ("Revenue", "COGS", "Gross_Profit", "Gross_Margin", "SGA", "RD", "EBITDA", "EBITDA_Margin"):
        t = trends[key]
        row = {"Metric": t["label"], "Direction (first to last)": t["direction_first_to_last"]}
        for month, change in t["mom_change"].items():
            if change is not None:
                row[f"Change in {month}"] = f"{change:+.1f}{' pp' if t['mom_change_unit'] == 'percentage points' else '%'}"
        rows.append(row)
    st.dataframe(pd.DataFrame(rows).fillna("-"), use_container_width=True, hide_index=True)
    st.caption("Margin changes are shown in percentage points (pp); amount changes in %.")
