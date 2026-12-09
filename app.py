"""
FinSight AI - AI-powered FP&A web application.
Start with:  streamlit run app.py
"""
import streamlit as st

# set_page_config must be the first Streamlit command
st.set_page_config(page_title="FinSight AI", page_icon="📈", layout="wide", initial_sidebar_state="expanded")

from components.sidebar import render_sidebar          # noqa: E402
from components.ui_components import inject_css, no_data_notice, page_header  # noqa: E402
from components.dashboard import render_dashboard      # noqa: E402
from utils.state import (                              # noqa: E402
    PAGE_ANALYSIS, PAGE_CHAT, PAGE_DASHBOARD, PAGE_FORECAST, PAGE_INSIGHTS, PAGE_REPORTS,
    PAGE_UPLOAD, PAGE_VARIANCE, go_to_page, has_data, init_state,
)
from views import (                                    # noqa: E402
    analysis_page, chat_page, forecast_page, insights_page, reports_page, upload_page, variance_page,
)


def main() -> None:
    init_state()
    inject_css()
    page = render_sidebar()

    if page == PAGE_UPLOAD:
        upload_page.render()
        return

    if not has_data():
        page_header(page, "No data yet")
        no_data_notice(go_to_page(PAGE_UPLOAD))
        return

    df = st.session_state["df"]
    company = st.session_state["company_name"]
    simulated = st.session_state["is_simulated"]

    try:
        if page == PAGE_DASHBOARD:
            render_dashboard(df, company, simulated)
        elif page == PAGE_ANALYSIS:
            analysis_page.render(df, company, simulated)
        elif page == PAGE_VARIANCE:
            variance_page.render(df, company, simulated)
        elif page == PAGE_FORECAST:
            forecast_page.render(df, company, simulated)
        elif page == PAGE_INSIGHTS:
            insights_page.render(df, company, simulated)
        elif page == PAGE_CHAT:
            chat_page.render(df, company, simulated)
        elif page == PAGE_REPORTS:
            reports_page.render(df, company, simulated)
    except Exception as exc:     # show a readable message instead of a raw traceback
        st.error(f"Something went wrong on this page: {exc}")
        st.exception(exc)


main()
