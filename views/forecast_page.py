"""Module 4: Three-month financial forecast."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts
from components.ui_components import page_header, show_plotly, show_table, simulated_banner
from modules.forecasting import (
    FORECAST_DISCLAIMER, FORECAST_METHODS, ForecastError, generate_forecast,
)

_CHART_METRICS = [("Revenue", "Revenue"), ("COGS", "Cost of Sales"), ("Gross_Profit", "Gross Profit"),
                  ("Gross_Margin", "Gross Margin %"), ("SGA", "SG&A"), ("RD", "R&D"), ("EBITDA", "EBITDA")]


def render(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header("Financial Forecast", "Estimated performance for the next three months")
    simulated_banner(is_simulated, company_name)
    st.info(FORECAST_DISCLAIMER)

    left, right = st.columns(2)
    with left:
        method = st.selectbox("Forecasting method", list(FORECAST_METHODS),
                              format_func=lambda k: FORECAST_METHODS[k].label,
                              help="Try different methods - big differences between them show how uncertain the outlook is.")
        st.caption(FORECAST_METHODS[method].description)
    with right:
        max_history = len(df)
        lookback = st.slider("Months of history to use", min_value=1, max_value=max(max_history, 2),
                             value=min(6, max(max_history, 1)), disabled=max_history < 2)

    try:
        result = generate_forecast(df, method=method, periods=3, lookback_months=lookback)
    except ForecastError as exc:
        st.error(str(exc))
        return

    for note in result.warnings:
        st.warning(note)

    cols = ["Month", "Revenue", "COGS", "Gross_Profit", "Gross_Margin", "SGA", "RD", "EBITDA", "EBITDA_Margin"]
    names = {"COGS": "Cost of Sales", "Gross_Profit": "Gross Profit", "Gross_Margin": "Gross Margin %",
             "SGA": "SG&A", "RD": "R&D", "EBITDA_Margin": "EBITDA Margin %"}
    st.subheader("Historical actuals (used as input)")
    show_table(result.history[cols].rename(columns=names))
    st.subheader("Forecast (estimates)")
    show_table(result.forecast[cols].rename(columns=names))
    st.caption("₹ Lakhs; margins in %. Orange = forecast, navy = actual, grey dotted = budget.")

    st.subheader("Charts")
    tabs = st.tabs([label for _, label in _CHART_METRICS])
    for tab, (key, _) in zip(tabs, _CHART_METRICS):
        with tab:
            show_plotly(charts.forecast_chart(result, key, df))

    with st.expander("Forecast assumptions", expanded=True):
        for note in result.assumptions:
            st.markdown(f"- {note}")

    st.subheader("Method comparison (forecast revenue and EBITDA)")
    rows = []
    for key, spec in FORECAST_METHODS.items():
        try:
            alt = generate_forecast(df, method=key, periods=3, lookback_months=lookback)
        except ForecastError:
            continue
        row = {"Method": spec.label}
        for _, r in alt.forecast.iterrows():
            row[f"Revenue {r['Month']}"] = r["Revenue"]
        row[f"EBITDA {alt.forecast['Month'].iloc[-1]}"] = alt.forecast["EBITDA"].iloc[-1]
        rows.append(row)
    if rows:
        show_table(pd.DataFrame(rows))
        st.caption("A wide spread between methods means the forecast is highly uncertain.")
