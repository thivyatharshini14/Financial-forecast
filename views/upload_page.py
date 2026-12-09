"""Module 1: Upload Financial Data."""
from __future__ import annotations

import streamlit as st

from components.ui_components import page_header, show_table
from modules.data_loader import (
    DataLoadError, get_sample_excel_bytes, list_excel_sheets, load_and_validate, load_sample_data,
)
from utils.config import REQUIRED_COLUMNS, SAMPLE_COMPANY_NAME
from utils.state import PAGE_DASHBOARD, clear_dataset, get_df, go_to_page, set_dataset


def render() -> None:
    page_header("Upload Financial Data",
                "Upload an Excel file with monthly budget and actual figures (₹ Lakhs), or try the simulated sample.")

    st.markdown("**Expected columns:** " + ", ".join(f"`{c}`" for c in REQUIRED_COLUMNS))
    left, right = st.columns(2)
    with left:
        st.download_button("⬇️ Download sample Excel template", data=get_sample_excel_bytes(),
                           file_name="sample_financial_data.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           help="Simulated data for ABC Technologies Pvt. Ltd. - use it as a template for your own data.")
    with right:
        if st.button("Load simulated sample data (ABC Technologies)", type="primary"):
            try:
                set_dataset(load_sample_data(), SAMPLE_COMPANY_NAME, True, "Sample file")
                st.success("Sample data loaded. It is SIMULATED data for a fictional company.")
            except DataLoadError as exc:
                st.error(str(exc))

    st.divider()
    st.subheader("Upload your own file")
    uploaded = st.file_uploader("Excel file (.xlsx or .xls)", type=["xlsx", "xls"])
    if uploaded is not None:
        _handle_upload(uploaded)

    current = get_df()
    if current is not None:
        st.divider()
        st.subheader("Data currently loaded")
        st.caption(f"{st.session_state['company_name']} - source: {st.session_state['source_name']} - "
                   + ("SIMULATED data" if st.session_state["is_simulated"] else "user-supplied data"))
        show_table(current.drop(columns=["Month_Date"]))
        c1, c2 = st.columns(2)
        with c1:
            st.button("Open the dashboard", on_click=go_to_page(PAGE_DASHBOARD))
        with c2:
            st.button("Remove loaded data", on_click=clear_dataset)


def _handle_upload(uploaded) -> None:
    try:
        sheets = list_excel_sheets(uploaded)
    except DataLoadError as exc:
        st.error(str(exc))
        return
    sheet = sheets[0]
    if len(sheets) > 1:
        sheet = st.selectbox("This workbook has several worksheets - choose the one with your financial data",
                             sheets, index=0)
    try:
        raw, result = load_and_validate(uploaded, sheet)
    except DataLoadError as exc:
        st.error(str(exc))
        return

    st.markdown("**Preview of the selected worksheet (as read from the file)**")
    st.dataframe(raw.head(50).astype("object").fillna("").astype(str), use_container_width=True)

    for message in result.errors:
        st.error(message)
    for message in result.warnings:
        st.warning(message)

    if not result.is_valid:
        st.error("The file was **not loaded** because of the problem(s) above. Please correct the Excel file "
                 "and upload it again.")
        return

    st.success(f"Validation passed: {len(result.data)} month(s) found "
               f"({result.data['Month'].iloc[0]} to {result.data['Month'].iloc[-1]}).")
    company = st.text_input("Company name (shown in reports)", value=st.session_state.get("company_name") or "")
    simulated = st.checkbox("This is simulated / sample data (not real company data)",
                            value=False, help="Ticking this adds a 'simulated data' label to the dashboard and reports.")
    if st.button("Use this data in FinSight AI", type="primary"):
        set_dataset(result.data, company.strip() or "Your Company", simulated, uploaded.name)
        st.success("Data loaded. Use the sidebar to open the Dashboard and other pages.")
        st.rerun()
