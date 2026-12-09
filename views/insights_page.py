"""Module 5A: AI-generated (or rule-based) financial insights."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components.ui_components import ai_source_badge, page_header, simulated_banner
from modules.ai_insights import build_management_facts, generate_ai_insights, get_rule_based_result
from modules.forecasting import ForecastError, generate_forecast
from utils.state import get_agent


def render(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header("AI Financial Insights", "Revenue, expenses, margins, EBITDA, variances, risks and questions to investigate")
    simulated_banner(is_simulated, company_name)

    agent = get_agent()
    if not agent.is_available:
        st.caption("Basic mode: add an Anthropic API key to .env for AI-written insights.")

    try:
        forecast = generate_forecast(df)
    except ForecastError:
        forecast = None

    c1, c2 = st.columns(2)
    with c1:
        label = "✨ Generate AI insights" if agent.is_available else "✨ Generate insights (built-in)"
        if st.button(label, type="primary"):
            with st.spinner("Analysing your financial data..."):
                facts = build_management_facts(df, forecast, company_name, is_simulated)
                st.session_state["insights"] = generate_ai_insights(facts, agent, df, forecast, company_name, is_simulated)
    with c2:
        if agent.is_available and st.button("Use built-in rule-based insights instead"):
            st.session_state["insights"] = get_rule_based_result(df, forecast, company_name, is_simulated)

    result = st.session_state.get("insights")
    if result is None:
        st.caption("Click the button to generate insights for the loaded data.")
        return
    ai_source_badge(result.source)
    st.markdown(result.markdown)
    st.caption("Insights describe what the numbers show; any possible causes are suggestions to investigate, "
               "not confirmed facts. Forecasts are estimates.")
