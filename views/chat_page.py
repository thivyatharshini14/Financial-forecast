"""Module 5B: AI chat assistant."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from components.ui_components import page_header, simulated_banner
from modules.chatbot import EXAMPLE_QUESTIONS, answer_question
from utils.state import get_agent, get_toolkit


def _show_message(message: dict) -> None:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant":
            st.caption(f"Answer source: {message.get('source', '')}")
            if message.get("tools"):
                with st.expander("Financial tools used for this answer"):
                    for tool in message["tools"]:
                        args = ", ".join(f"{k}={v}" for k, v in tool["input"].items()) or "no arguments"
                        st.markdown(f"- `{tool['name']}` ({args})")


def render(df: pd.DataFrame, company_name: str, is_simulated: bool) -> None:
    page_header("AI Chat Assistant", "Ask questions about the uploaded data in plain English")
    simulated_banner(is_simulated, company_name)

    agent = get_agent()
    if not agent.is_available:
        st.caption("Basic mode: add an Anthropic API key to .env for full AI conversation.")

    history = st.session_state["chat_history"]
    for message in history:
        _show_message(message)

    st.markdown("**Try an example question:**")
    pending = None
    columns = st.columns(2)
    for i, question in enumerate(EXAMPLE_QUESTIONS):
        if columns[i % 2].button(question, key=f"example_{i}"):
            pending = question
    typed = st.chat_input("Ask about revenue, margins, EBITDA, budget variances, forecasts, risks...")
    question = typed or pending

    if question:
        history.append({"role": "user", "content": question})
        _show_message(history[-1])
        with st.chat_message("assistant"):
            with st.spinner("Working it out from your data..."):
                answer = answer_question(question, get_toolkit(), agent, history[:-1])
        history.append({"role": "assistant", "content": answer.text, "source": answer.source,
                        "tools": answer.tools_used, "notice": answer.notice})
        st.rerun()

    if history and st.button("Clear conversation"):
        st.session_state["chat_history"] = []
        st.rerun()
