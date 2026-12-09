"""Reusable Streamlit UI pieces: styling, KPI cards, banners, tables, charts."""
from __future__ import annotations

import html
from typing import Callable, Optional

import pandas as pd
import streamlit as st

from utils.config import APP_NAME

_CSS = """
<style>
.block-container {padding-top: 4.5rem; padding-bottom: 2rem; max-width: 1400px;}
h1, h2, h3 {color: #0F172A; letter-spacing: -0.01em;}
.page-title {font-size: 1.7rem; font-weight: 700; color: #0F172A; margin-bottom: 0; line-height: 1.3;}
.page-subtitle {color: #64748B; margin-top: 2px; margin-bottom: 14px;}
.kpi-card {background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 14px 16px;
           box-shadow: 0 1px 2px rgba(15,23,42,0.05); margin-bottom: 12px; min-height: 112px;}
.kpi-label {font-size: 0.74rem; font-weight: 600; text-transform: uppercase; letter-spacing: .05em; color: #64748B;}
.kpi-value {font-size: 1.65rem; font-weight: 700; color: #1E3A8A; margin: 4px 0 2px 0;}
.kpi-delta {font-size: 0.80rem; font-weight: 500;}
.kpi-good {color: #16A34A;} .kpi-bad {color: #DC2626;} .kpi-neutral {color: #64748B;}
.sim-banner {background: #FEF3C7; border: 1px solid #F59E0B; color: #92400E; border-radius: 10px;
             padding: 8px 14px; font-size: 0.88rem; margin-bottom: 14px;}
.brand {background: linear-gradient(135deg, #1E3A8A, #0EA5E9); color: white; border-radius: 12px;
        padding: 14px 16px; margin-bottom: 14px;}
.brand-name {font-size: 1.35rem; font-weight: 700;} .brand-tag {font-size: 0.78rem; opacity: .9;}
.status-pill {display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 600;}
.pill-good {background: #DCFCE7; color: #166534;} .pill-warn {background: #FEF3C7; color: #92400E;}
</style>
"""


def inject_css() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)


def page_header(title: str, subtitle: str = "") -> None:
    st.markdown(f'<div class="page-title">{html.escape(title)}</div>'
                f'<div class="page-subtitle">{html.escape(subtitle)}</div>', unsafe_allow_html=True)


def simulated_banner(is_simulated: bool, company_name: str = "") -> None:
    return  # banner intentionally hidden in the app; PDF/Excel reports still carry the simulated-data label
    if is_simulated:
        st.markdown('<div class="sim-banner"><b>Simulated data.</b> The figures'
                    + (f" for {html.escape(company_name)}" if company_name else "")
                    + " are simulated for demonstration and are not real company financial information.</div>",
                    unsafe_allow_html=True)


def no_data_notice(go_to_upload: Optional[Callable] = None) -> None:
    """Shown on every analysis page when nothing has been uploaded yet."""
    st.warning("**No financial data has been uploaded yet.** Upload an Excel file, or load the built-in "
               "simulated sample data, to use this page.")
    if go_to_upload is not None:
        st.button("Go to Upload Financial Data", on_click=go_to_upload, type="primary")


def kpi_card(label: str, value: str, delta: str = "", tone: str = "neutral") -> str:
    """HTML for one KPI card. tone: 'good' | 'bad' | 'neutral'."""
    return (f'<div class="kpi-card"><div class="kpi-label">{html.escape(label)}</div>'
            f'<div class="kpi-value">{html.escape(value)}</div>'
            f'<div class="kpi-delta kpi-{tone}">{html.escape(delta)}</div></div>')


def render_kpi_grid(cards: list[dict], per_row: int = 3) -> None:
    """cards: list of dicts with keys label, value, delta, tone."""
    for start in range(0, len(cards), per_row):
        columns = st.columns(per_row)
        for column, card in zip(columns, cards[start:start + per_row]):
            with column:
                st.markdown(kpi_card(card["label"], card["value"], card.get("delta", ""), card.get("tone", "neutral")),
                            unsafe_allow_html=True)


def show_plotly(fig) -> None:
    """Single place that draws Plotly charts (easy to change if Streamlit's API changes)."""
    st.plotly_chart(fig, use_container_width=True)


def _status_style(series: pd.Series) -> list[str]:
    styles = []
    for value in series:
        if value == "Favourable":
            styles.append("background-color:#DCFCE7;color:#166534;font-weight:600")
        elif value == "Unfavourable":
            styles.append("background-color:#FEE2E2;color:#991B1B;font-weight:600")
        else:
            styles.append("")
    return styles


def show_table(df: pd.DataFrame, decimals: int = 2, status_col: Optional[str] = None,
               formats: Optional[dict] = None) -> None:
    """Show a DataFrame with numbers formatted to `decimals`, N/A for blanks, coloured status column."""
    fmt = {c: f"{{:,.{decimals}f}}" for c in df.columns if pd.api.types.is_float_dtype(df[c])}
    fmt.update(formats or {})
    styler = df.style.format(fmt, na_rep="N/A")
    if status_col and status_col in df.columns:
        styler = styler.apply(_status_style, subset=[status_col])
    st.dataframe(styler, use_container_width=True, hide_index=True)


def ai_source_badge(source: str) -> None:
    st.caption(f"Source: {source}")


def footer_note() -> None:
    st.caption(f"{APP_NAME} - figures in ₹ Lakhs. Forecasts are estimates, not guarantees.")
