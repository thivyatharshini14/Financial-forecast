"""Management report page: PDF and Excel downloads."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components.ui_components import page_header, simulated_banner
from modules.ai_insights import get_rule_based_result
from modules.financial_calculations import get_period_text
from modules.forecasting import FORECAST_METHODS, ForecastError, generate_forecast
from modules.report_generator import generate_excel_report, generate_pdf_report


def render(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header("Management Reports", "Download a PDF management report or an Excel workbook")
    simulated_banner(is_simulated, company_name)

    name = st.text_input("Company name on the report", value=company_name or "Your Company")
    st.caption(f"Reporting period: {get_period_text(df)}")
    method = st.selectbox("Forecast method used in the report", list(FORECAST_METHODS),
                          format_func=lambda k: FORECAST_METHODS[k].label)

    insights = st.session_state.get("insights")
    if insights is not None:
        st.success(f"The report will include the insights you generated on the AI Financial Insights page "
                   f"(source: {insights.source}).")
    else:
        st.info("No insights generated yet - the report will include built-in rule-based insights. "
                "Generate AI insights first (AI Financial Insights page) to include them instead.")

    try:
        forecast = generate_forecast(df, method=method)
    except ForecastError as exc:
        forecast = None
        st.warning(f"The forecast section will be left out: {exc}")

    c1, c2 = st.columns(2)
    with c1:
        if st.button("Create PDF report", type="primary"):
            try:
                with st.spinner("Building the PDF..."):
                    used = insights or get_rule_based_result(df, forecast, name, is_simulated)
                    st.session_state["report_pdf"] = generate_pdf_report(df, forecast, used, name, is_simulated)
            except Exception as exc:
                st.error(f"The PDF could not be created: {exc}")
        if st.session_state.get("report_pdf"):
            st.download_button("⬇️ Download PDF report", data=st.session_state["report_pdf"],
                               file_name="FinSight_Management_Report.pdf", mime="application/pdf")
    with c2:
        if st.button("Create Excel export", type="primary"):
            try:
                with st.spinner("Building the Excel workbook..."):
                    st.session_state["report_xlsx"] = generate_excel_report(df, forecast, name, is_simulated)
            except Exception as exc:
                st.error(f"The Excel file could not be created: {exc}")
        if st.session_state.get("report_xlsx"):
            st.download_button("⬇️ Download Excel workbook", data=st.session_state["report_xlsx"],
                               file_name="FinSight_Analysis.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    st.caption("The PDF prints amounts as 'Rs.' because standard PDF fonts cannot draw the ₹ symbol. "
               "Simulated data and forecasts are labelled in both files.")
