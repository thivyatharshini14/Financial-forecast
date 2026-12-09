"""Module 3: Budget vs Actual variance analysis."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts
from components.ui_components import page_header, show_plotly, show_table, simulated_banner
from modules.financial_calculations import METRICS, available_metric_keys
from modules.variance_analysis import (
    FAVOURABLE, OVERALL_LABEL, UNFAVOURABLE, build_variance_table, ebitda_variance_bridge,
)


def render(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header("Budget vs Actual", "Variance = Actual - Budget. Green = favourable, red = unfavourable.")
    simulated_banner(is_simulated, company_name)

    months = df["Month"].tolist()
    keys = available_metric_keys(df)
    left, right = st.columns(2)
    with left:
        chosen_months = st.multiselect("Filter by month", months, default=months)
    with right:
        chosen_keys = st.multiselect("Filter by metric", keys, default=keys, format_func=lambda k: METRICS[k].label)
    if not chosen_months or not chosen_keys:
        st.info("Select at least one month and one metric.")
        return

    table = build_variance_table(df, months=chosen_months, metric_keys=chosen_keys)
    overall = table[table["Month"] == OVERALL_LABEL]
    fav = int((overall["Status"] == FAVOURABLE).sum())
    unfav = int((overall["Status"] == UNFAVOURABLE).sum())
    c1, c2, c3 = st.columns(3)
    c1.metric("Metrics reviewed", len(overall))
    c2.metric("Favourable (overall)", fav)
    c3.metric("Unfavourable (overall)", unfav)

    st.subheader("Overall variance (selected months)")
    show_table(overall.drop(columns=["Month", "Metric_Key", "Note"]), status_col="Status")

    st.subheader("Monthly variance detail")
    detail = table[table["Month"] != OVERALL_LABEL].drop(columns=["Metric_Key"])
    show_table(detail.drop(columns=["Note"]), status_col="Status")
    notes = sorted({n for n in table["Note"] if n})
    st.caption("Rules: revenue and profit above budget = favourable; expenses above budget = unfavourable; "
               "margin variances are in percentage points (pp). " + " ".join(notes))

    st.subheader("Charts")
    metric = st.selectbox("Metric to chart", chosen_keys, format_func=lambda k: METRICS[k].label)
    metric_rows = table[table["Metric_Key"] == metric]
    left, right = st.columns(2)
    with left:
        show_plotly(charts.variance_bar(metric_rows, f"{METRICS[metric].label}: variance by month"))
    with right:
        show_plotly(charts.budget_vs_actual_bar(df[df["Month"].isin(chosen_months)], metric))

    st.subheader("What drove the EBITDA variance?")
    show_plotly(charts.ebitda_waterfall(ebitda_variance_bridge(df, chosen_months)))
    st.caption("Each bar shows how much a line item helped (green) or hurt (red) EBITDA versus budget.")

    st.download_button("⬇️ Download this variance table (CSV)", data=table.to_csv(index=False).encode("utf-8"),
                       file_name="variance_analysis.csv", mime="text/csv")
