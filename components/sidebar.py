"""Left navigation sidebar."""
from __future__ import annotations

import html

import streamlit as st

from utils.config import APP_NAME, APP_TAGLINE, get_settings
from utils.state import (
    PAGE_ANALYSIS, PAGE_CHAT, PAGE_DASHBOARD, PAGE_FORECAST, PAGE_INSIGHTS, PAGE_REPORTS,
    PAGE_UPLOAD, PAGE_VARIANCE, has_data,
)

_ICONS = {
    PAGE_DASHBOARD: "📊", PAGE_UPLOAD: "📁", PAGE_ANALYSIS: "📈", PAGE_VARIANCE: "⚖️",
    PAGE_FORECAST: "🔮", PAGE_INSIGHTS: "💡", PAGE_CHAT: "💬", PAGE_REPORTS: "📄",
}
_ORDER = [PAGE_DASHBOARD, PAGE_UPLOAD, PAGE_ANALYSIS, PAGE_VARIANCE, PAGE_FORECAST,
          PAGE_INSIGHTS, PAGE_CHAT, PAGE_REPORTS]


def render_sidebar() -> str:
    """Draw the sidebar and return the name of the selected page."""
    with st.sidebar:
        st.markdown(f'<div class="brand"><div class="brand-name">📈 {html.escape(APP_NAME)}</div>'
                    f'<div class="brand-tag">{html.escape(APP_TAGLINE)}</div></div>', unsafe_allow_html=True)
        selected = st.radio("Navigation", _ORDER, key="nav_page", label_visibility="collapsed",
                            format_func=lambda page: f"{_ICONS[page]}  {page}")
        st.divider()

        if has_data():
            df = st.session_state["df"]
            st.markdown("**Data loaded**")
            st.caption(f"{st.session_state['company_name'] or 'Company'}  \n"
                       f"{len(df)} month(s): {df['Month'].iloc[0]} to {df['Month'].iloc[-1]}  \n"
                       + ("Simulated data" if st.session_state["is_simulated"] else "User-supplied data"))
        else:
            st.markdown("**No data loaded**")
            st.caption("Upload an Excel file or load the sample data.")

        settings = get_settings()
        st.caption("AI chat: on" if settings.has_api_key else "AI chat: basic mode (no API key)")
        st.caption("Figures in ₹ Lakhs. Forecasts are estimates, not guarantees.")
    return selected
