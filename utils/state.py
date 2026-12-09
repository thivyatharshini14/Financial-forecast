"""Streamlit session-state helpers: where the uploaded data and results are remembered."""
from __future__ import annotations

from typing import Optional

import pandas as pd
import streamlit as st

from modules.agent_tools import FinancialToolkit
from modules.ai_agent import FinSightAgent

# Navigation page names (shared by the sidebar and the page router)
PAGE_DASHBOARD = "Dashboard"
PAGE_UPLOAD = "Upload Financial Data"
PAGE_ANALYSIS = "Financial Analysis"
PAGE_VARIANCE = "Budget vs Actual"
PAGE_FORECAST = "Financial Forecast"
PAGE_INSIGHTS = "AI Financial Insights"
PAGE_CHAT = "AI Chat Assistant"
PAGE_REPORTS = "Management Reports"
PAGES = [PAGE_DASHBOARD, PAGE_UPLOAD, PAGE_ANALYSIS, PAGE_VARIANCE,
         PAGE_FORECAST, PAGE_INSIGHTS, PAGE_CHAT, PAGE_REPORTS]

_DEFAULTS = {
    "df": None,                 # validated financial data (DataFrame) or None
    "company_name": "",
    "is_simulated": True,
    "source_name": "",
    "insights": None,           # InsightsResult
    "chat_history": [],         # list of {"role", "content", ...}
    "report_pdf": None,
    "report_xlsx": None,
    "nav_page": PAGE_DASHBOARD,
}


def init_state() -> None:
    for key, value in _DEFAULTS.items():
        if key not in st.session_state:
            st.session_state[key] = value if not isinstance(value, list) else list(value)


def has_data() -> bool:
    return st.session_state.get("df") is not None


def get_df() -> Optional[pd.DataFrame]:
    return st.session_state.get("df")


def set_dataset(df: pd.DataFrame, company_name: str, is_simulated: bool, source_name: str) -> None:
    """Store new data and clear everything that was derived from the previous data."""
    st.session_state["df"] = df
    st.session_state["company_name"] = company_name
    st.session_state["is_simulated"] = is_simulated
    st.session_state["source_name"] = source_name
    st.session_state["insights"] = None
    st.session_state["chat_history"] = []
    st.session_state["report_pdf"] = None
    st.session_state["report_xlsx"] = None


def clear_dataset() -> None:
    set_dataset(None, "", True, "")


def get_toolkit() -> FinancialToolkit:
    return FinancialToolkit(st.session_state["df"], st.session_state["company_name"],
                            st.session_state["is_simulated"])


def get_agent() -> FinSightAgent:
    return FinSightAgent(get_toolkit())


def go_to_page(page: str):
    """Returns a callback that switches the sidebar page (use with st.button(on_click=...))."""
    def _go() -> None:
        st.session_state["nav_page"] = page
    return _go
