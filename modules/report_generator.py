"""
Management report generation.

* generate_pdf_report()   -> bytes of a multi-section PDF (ReportLab)
* generate_excel_report() -> bytes of an Excel workbook (Pandas + OpenPyXL)

Notes
-----
* ReportLab's built-in fonts cannot draw the ₹ symbol, so the PDF writes "Rs." and "Lakhs".
* Simulated data and forecasts are labelled clearly in both outputs.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Optional

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from modules.ai_insights import (
    InsightsResult, generate_rule_based_insights,
)
from modules.financial_calculations import (
    METRICS, calculate_kpis, get_monthly_performance, get_period_text,
)
from modules.forecasting import FORECAST_DISCLAIMER, ForecastResult, combine_history_and_forecast
from modules.variance_analysis import (
    OVERALL_LABEL, build_variance_table, ebitda_variance_bridge,
)
from utils.config import APP_NAME
from utils.helpers import is_missing

NAVY = colors.HexColor("#1E3A8A")
GREY = colors.HexColor("#64748B")
LIGHT = colors.HexColor("#F1F5F9")
AMBER = colors.HexColor("#FEF3C7")
GREEN = colors.HexColor("#166534")
RED = colors.HexColor("#991B1B")


# ================================================================== text helpers
_REPLACEMENTS = {"₹": "Rs.", "→": "->", "≈": "~", "≥": ">=", "≤": "<=", "–": "-", "—": "-",
                 "“": '"', "”": '"', "‘": "'", "’": "'", "•": "-", "±": "+/-", "…": "...", "\u00a0": " "}


def pdf_safe(text: object) -> str:
    """Make text printable with ReportLab's standard fonts (e.g. ₹ -> Rs.)."""
    out = str(text)
    for old, new in _REPLACEMENTS.items():
        out = out.replace(old, new)
    return out.encode("cp1252", "replace").decode("cp1252")


def _xml(text: object) -> str:
    return pdf_safe(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _inline(text: str) -> str:
    """Escape text and convert **bold** to <b>bold</b>."""
    escaped = _xml(text).replace("`", "")
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)


def _num(value: object, decimals: int = 2) -> str:
    return "N/A" if is_missing(value) else f"{float(value):,.{decimals}f}"


def _styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("t", parent=base["Title"], fontName="Helvetica-Bold", fontSize=22,
                                textColor=NAVY, alignment=TA_CENTER, spaceAfter=4),
        "subtitle": ParagraphStyle("st", parent=base["Normal"], fontSize=11, textColor=GREY,
                                   alignment=TA_CENTER, spaceAfter=2),
        "h1": ParagraphStyle("h1", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=14,
                             textColor=NAVY, spaceBefore=12, spaceAfter=6, keepWithNext=1),
        "h2": ParagraphStyle("h2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=11,
                             textColor=colors.HexColor("#0F172A"), spaceBefore=8, spaceAfter=4, keepWithNext=1),
        "body": ParagraphStyle("b", parent=base["Normal"], fontSize=9.5, leading=13),
        "bullet": ParagraphStyle("bl", parent=base["Normal"], fontSize=9.5, leading=13, leftIndent=14,
                                 bulletIndent=4, spaceAfter=2),
        "small": ParagraphStyle("s", parent=base["Normal"], fontSize=8, leading=10, textColor=GREY),
        "banner": ParagraphStyle("bn", parent=base["Normal"], fontSize=9, leading=12,
                                 textColor=colors.HexColor("#92400E")),
        "cell": ParagraphStyle("c", parent=base["Normal"], fontSize=8, leading=10),
    }


def _table(data: list[list[str]], col_widths: list[float], header_rows: int = 1,
           highlight_rows: Optional[list[int]] = None, highlight_color=AMBER,
           status_col: Optional[int] = None) -> Table:
    table = Table(data, colWidths=col_widths, repeatRows=header_rows)
    style = [
        ("BACKGROUND", (0, 0), (-1, header_rows - 1), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, header_rows - 1), colors.white),
        ("FONTNAME", (0, 0), (-1, header_rows - 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, header_rows), (-1, -1), [colors.white, LIGHT]),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    for r in highlight_rows or []:
        style.append(("BACKGROUND", (0, r), (-1, r), highlight_color))
    if status_col is not None:
        for r in range(header_rows, len(data)):
            value = str(data[r][status_col])
            if value == "Favourable":
                style.append(("TEXTCOLOR", (status_col, r), (status_col, r), GREEN))
            elif value == "Unfavourable":
                style.append(("TEXTCOLOR", (status_col, r), (status_col, r), RED))
            style.append(("ALIGN", (status_col, r), (status_col, r), "CENTER"))
    table.setStyle(TableStyle(style))
    return table


def _bar_chart(categories: list[str], series: dict[str, list[float]], title: str,
               palette: list, width: float = 470, height: float = 190) -> Drawing:
    """A simple grouped bar chart drawn with ReportLab (no extra libraries needed)."""
    drawing = Drawing(width, height)
    chart = VerticalBarChart()
    chart.x, chart.y = 45, 38
    chart.width, chart.height = width - 70, height - 80
    chart.data = [list(map(float, v)) for v in series.values()]
    chart.categoryAxis.categoryNames = categories
    chart.categoryAxis.labels.fontSize = 8
    chart.categoryAxis.labels.fontName = "Helvetica"
    chart.valueAxis.labels.fontSize = 8
    chart.valueAxis.labels.fontName = "Helvetica"
    chart.valueAxis.valueMin = min(0.0, min(min(v) for v in chart.data))
    chart.valueAxis.visibleGrid = True
    chart.valueAxis.gridStrokeColor = colors.HexColor("#E2E8F0")
    chart.groupSpacing = 10
    chart.barSpacing = 2
    for i, color in enumerate(palette[:len(chart.data)]):
        chart.bars[i].fillColor = color
        chart.bars[i].strokeColor = None
    drawing.add(chart)
    drawing.add(String(width / 2, height - 14, pdf_safe(title), fontSize=10, fontName="Helvetica-Bold",
                       textAnchor="middle", fillColor=NAVY))
    legend = Legend()
    legend.x, legend.y = width / 2 - 60 * len(series) / 2, 14
    legend.fontSize = 8
    legend.columnMaximum = 1
    legend.alignment = "right"
    legend.colorNamePairs = [(palette[i], pdf_safe(name)) for i, name in enumerate(series)]
    drawing.add(legend)
    return drawing


def _markdown_to_flowables(markdown: str, styles: dict[str, ParagraphStyle]) -> list:
    """Very small Markdown -> ReportLab converter (headings, bullets, bold, paragraphs)."""
    flowables: list = []
    for raw in markdown.splitlines():
        line = raw.strip()
        if not line or re.match(r"^\|?[\s\-:|]+\|?$", line):
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        bullet = re.match(r"^[-*•]\s+(.*)$", line)
        numbered = re.match(r"^\d+[.)]\s+(.*)$", line)
        if heading:
            flowables.append(Paragraph(_inline(heading.group(2)), styles["h2"]))
        elif bullet:
            flowables.append(Paragraph(_inline(bullet.group(1)), styles["bullet"], bulletText="-"))
        elif numbered:
            flowables.append(Paragraph(_inline(numbered.group(1)), styles["bullet"], bulletText="-"))
        else:
            flowables.append(Paragraph(_inline(line.replace("|", " | ")), styles["body"]))
    return flowables


# ================================================================== PDF
def generate_pdf_report(df: pd.DataFrame, forecast: Optional[ForecastResult], insights: Optional[InsightsResult],
                        company_name: str, is_simulated: bool) -> bytes:
    """Build the management report and return it as PDF bytes."""
    styles = _styles()
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=18 * mm,
                            title=f"{APP_NAME} Management Report", author=APP_NAME)
    width = A4[0] - 36 * mm

    data = get_monthly_performance(df).sort_values("Month_Date").reset_index(drop=True)
    actual, budget = calculate_kpis(df, "Actual"), calculate_kpis(df, "Budget")
    variance = build_variance_table(df)
    bridge = ebitda_variance_bridge(df)
    months = data["Month"].tolist()
    story: list = []

    # ---- cover block ------------------------------------------------------------------
    story += [Paragraph(_xml(company_name or "Company"), styles["title"]),
              Paragraph("Management Financial Report", styles["subtitle"]),
              Paragraph(f"Reporting period: {_xml(get_period_text(df))} &nbsp;|&nbsp; Amounts in Rs. Lakhs",
                        styles["subtitle"]),
              Paragraph(f"Generated by {APP_NAME} on {datetime.now():%d %b %Y, %H:%M}", styles["small"]),
              Spacer(1, 8)]
    notices = []
    if is_simulated:
        notices.append("<b>SIMULATED DATA.</b> All company figures in this report are simulated for "
                       "demonstration and must not be treated as real financial information.")
    notices.append("<b>FORECASTS</b> shown in this report are statistical estimates, not guarantees.")
    banner = Table([[Paragraph("<br/>".join(notices), styles["banner"])]], colWidths=[width])
    banner.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), AMBER),
                                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#F59E0B")),
                                ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 6),
                                ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story += [banner]

    # ---- 1. performance summary ---------------------------------------------------------
    story.append(Paragraph("1. Financial Performance Summary", styles["h1"]))
    kpi_rows = [["KPI", "Actual", "Budget", "Variance", "Var %", "Status"]]
    overall = variance[variance["Month"] == OVERALL_LABEL]
    for _, r in overall.iterrows():
        pct_metric = METRICS[r["Metric_Key"]].unit == "pct"
        unit = " pp" if pct_metric else ""
        kpi_rows.append([r["Metric"],
                         _num(r["Actual"]) + ("%" if pct_metric else ""), _num(r["Budget"]) + ("%" if pct_metric else ""),
                         _num(r["Variance"]) + unit,
                         "-" if is_missing(r["Variance_Pct"]) else f"{r['Variance_Pct']:+.1f}%", r["Status"]])
    if actual["Net_Profit"] is None:
        kpi_rows.append(["Net Profit", "N/A", "N/A", "N/A", "N/A", "Inputs not in data"])
    story.append(_table(kpi_rows, [width * 0.27, width * 0.14, width * 0.14, width * 0.15, width * 0.10, width * 0.20],
                        status_col=5))
    story.append(Paragraph("Amounts in Rs. Lakhs; margin rows in %, margin variance in percentage points (pp). "
                           "Variance = Actual - Budget. For expenses, a positive variance is unfavourable.", styles["small"]))
    if actual["Net_Profit"] is None:
        story.append(Paragraph("Net Profit is not shown because the data has no Depreciation, Interest and Tax "
                               "columns; it has not been estimated.", styles["small"]))

    # ---- 2. revenue ---------------------------------------------------------------------------
    story.append(Paragraph("2. Revenue Analysis", styles["h1"]))
    rows = [["Month", "Budget", "Actual", "Variance", "Var %"]]
    for _, r in data.iterrows():
        var = r["Revenue_Actual"] - r["Revenue_Budget"]
        pct = "N/A" if r["Revenue_Budget"] == 0 else f"{var / abs(r['Revenue_Budget']) * 100:+.1f}%"
        rows.append([r["Month"], _num(r["Revenue_Budget"]), _num(r["Revenue_Actual"]), _num(var), pct])
    story.append(_table(rows, [width * 0.28] + [width * 0.18] * 4))
    story.append(Spacer(1, 6))
    story.append(_bar_chart(months, {"Budget": data["Revenue_Budget"].tolist(), "Actual": data["Revenue_Actual"].tolist()},
                            "Revenue: Budget vs Actual (Rs. Lakhs)", [colors.HexColor("#94A3B8"), NAVY]))

    # ---- 3. expenses -----------------------------------------------------------------------------
    story.append(Paragraph("3. Expense Analysis", styles["h1"]))
    rows = [["Month", "COGS Bud", "COGS Act", "SG&A Bud", "SG&A Act", "R&D Bud", "R&D Act"]]
    for _, r in data.iterrows():
        rows.append([r["Month"]] + [_num(r[c]) for c in ("COGS_Budget", "COGS_Actual", "SGA_Budget",
                                                         "SGA_Actual", "RD_Budget", "RD_Actual")])
    rows.append(["Total", _num(budget["COGS"]), _num(actual["COGS"]), _num(budget["SGA"]), _num(actual["SGA"]),
                 _num(budget["RD"]), _num(actual["RD"])])
    story.append(_table(rows, [width * 0.19] + [width * 0.135] * 6, highlight_rows=[len(rows) - 1], highlight_color=LIGHT))
    story.append(Spacer(1, 6))
    story.append(_bar_chart(months, {"Cost of Sales": data["COGS_Actual"].tolist(), "SG&A": data["SGA_Actual"].tolist(),
                                     "R&D": data["RD_Actual"].tolist()},
                            "Actual Expenses by Month (Rs. Lakhs)",
                            [NAVY, colors.HexColor("#0EA5E9"), colors.HexColor("#F59E0B")]))

    # ---- 4. gross profit -----------------------------------------------------------------------------
    story.append(Paragraph("4. Gross Profit and Gross Margin", styles["h1"]))
    rows = [["Month", "GP Budget", "GP Actual", "GM% Budget", "GM% Actual", "GM Var (pp)"]]
    for _, r in data.iterrows():
        rows.append([r["Month"], _num(r["Gross_Profit_Budget"]), _num(r["Gross_Profit_Actual"]),
                     _num(r["Gross_Margin_Budget"], 1) + "%", _num(r["Gross_Margin_Actual"], 1) + "%",
                     _num(r["Gross_Margin_Actual"] - r["Gross_Margin_Budget"], 1)])
    rows.append(["Total", _num(budget["Gross_Profit"]), _num(actual["Gross_Profit"]),
                 _num(budget["Gross_Margin"], 1) + "%", _num(actual["Gross_Margin"], 1) + "%",
                 _num(actual["Gross_Margin"] - budget["Gross_Margin"], 1)])
    story.append(_table(rows, [width * 0.19] + [width * 0.162] * 5, highlight_rows=[len(rows) - 1], highlight_color=LIGHT))
    story.append(Paragraph("Gross Profit = Revenue - Cost of Sales. Gross Margin % = Gross Profit / Revenue x 100.", styles["small"]))

    # ---- 5. EBITDA ---------------------------------------------------------------------------------------
    story.append(Paragraph("5. EBITDA Analysis", styles["h1"]))
    rows = [["Month", "EBITDA Bud", "EBITDA Act", "Variance", "Margin Bud", "Margin Act"]]
    for _, r in data.iterrows():
        rows.append([r["Month"], _num(r["EBITDA_Budget"]), _num(r["EBITDA_Actual"]),
                     _num(r["EBITDA_Actual"] - r["EBITDA_Budget"]),
                     _num(r["EBITDA_Margin_Budget"], 1) + "%", _num(r["EBITDA_Margin_Actual"], 1) + "%"])
    rows.append(["Total", _num(budget["EBITDA"]), _num(actual["EBITDA"]), _num(bridge["EBITDA_Variance"]),
                 _num(budget["EBITDA_Margin"], 1) + "%", _num(actual["EBITDA_Margin"], 1) + "%"])
    story.append(_table(rows, [width * 0.19] + [width * 0.162] * 5, highlight_rows=[len(rows) - 1], highlight_color=LIGHT))
    story.append(Paragraph("EBITDA = Gross Profit - SG&A - R&D. EBITDA Margin % = EBITDA / Revenue x 100.", styles["small"]))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        f"<b>EBITDA variance bridge (full period):</b> Budget {_num(bridge['Budget_EBITDA'])} "
        f"| Revenue {bridge['Revenue_Impact']:+.2f} | Cost of Sales {bridge['COGS_Impact']:+.2f} "
        f"| SG&A {bridge['SGA_Impact']:+.2f} | R&D {bridge['RD_Impact']:+.2f} "
        f"| Actual {_num(bridge['Actual_EBITDA'])} (Rs. Lakhs).", styles["body"]))

    # ---- 6. variance table -------------------------------------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("6. Budget vs Actual Variance", styles["h1"]))
    rows = [["Month", "Metric", "Budget", "Actual", "Variance", "Var %", "Status"]]
    for _, r in variance.iterrows():
        pct_metric = METRICS[r["Metric_Key"]].unit == "pct"
        rows.append([r["Month"], r["Metric"], _num(r["Budget"]), _num(r["Actual"]), _num(r["Variance"]),
                     "-" if is_missing(r["Variance_Pct"]) else f"{r['Variance_Pct']:+.1f}%", r["Status"]])
    overall_rows = [i for i, row in enumerate(rows) if row[0] == OVERALL_LABEL]
    story.append(_table(rows, [width * 0.11, width * 0.22, width * 0.12, width * 0.12, width * 0.13, width * 0.10, width * 0.20],
                        highlight_rows=overall_rows, highlight_color=colors.HexColor("#DBEAFE"), status_col=6))
    story.append(Paragraph("Margin rows (%) show variance in percentage points. 'Overall' rows use full-period totals.",
                           styles["small"]))

    # ---- 7. forecast ----------------------------------------------------------------------------------------------
    story.append(Paragraph("7. Three-Month Financial Forecast (ESTIMATE)", styles["h1"]))
    if forecast is None:
        story.append(Paragraph("A forecast could not be produced from the available data.", styles["body"]))
    else:
        rows = [["Month", "Revenue", "Cost of Sales", "Gross Profit", "GM %", "SG&A", "R&D", "EBITDA"]]
        for _, r in forecast.forecast.iterrows():
            rows.append([f"{r['Month']} (F)", _num(r["Revenue"]), _num(r["COGS"]), _num(r["Gross_Profit"]),
                         _num(r["Gross_Margin"], 1) + "%", _num(r["SGA"]), _num(r["RD"]), _num(r["EBITDA"])])
        story.append(_table(rows, [width * 0.17] + [width * 0.1186] * 7, highlight_rows=list(range(1, len(rows))),
                            highlight_color=AMBER))
        story.append(Paragraph("(F) = forecast month (shaded). Amounts in Rs. Lakhs.", styles["small"]))
        story.append(Paragraph("Forecast assumptions", styles["h2"]))
        for note in forecast.assumptions:
            story.append(Paragraph(_inline(note), styles["bullet"], bulletText="-"))
        for note in forecast.warnings:
            story.append(Paragraph("<b>Caution:</b> " + _inline(note), styles["bullet"], bulletText="-"))

    # ---- 8. insights ----------------------------------------------------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("8. Financial Insights", styles["h1"]))
    if insights is not None:
        story.append(Paragraph(f"Source of this section: <b>{_xml(insights.source)}</b>. "
                               "Insights describe what the numbers show; possible causes are suggestions to investigate.",
                               styles["small"]))
        body = insights.markdown
        if insights.source == "Rule-based":
            # The last three rule-based sections are printed in Section 9, so don't print them twice.
            body = body.split("### Potential Financial Risks")[0]
        story += _markdown_to_flowables(body, styles)
    else:
        story.append(Paragraph("No insights were generated.", styles["body"]))

    # ---- 9. risks (always from deterministic checks) -------------------------------------------------------------------------
    story.append(Paragraph("9. Potential Risks and Areas for Investigation"
                           + (" (automated checks)" if insights is not None and insights.source != "Rule-based" else ""),
                           styles["h1"]))
    sections = generate_rule_based_insights(df, forecast, company_name, is_simulated)
    for name in ("Potential Financial Risks", "Areas Requiring Management Attention",
                 "Suggested Questions for Further Investigation"):
        block = [Paragraph(name, styles["h2"])]
        block += [Paragraph(_inline(item), styles["bullet"], bulletText="-") for item in sections[name]]
        story.append(KeepTogether(block))

    def _footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(GREY)
        label = "SIMULATED DATA - " if is_simulated else ""
        canvas.drawString(18 * mm, 10 * mm, pdf_safe(f"{label}{APP_NAME} management report - forecasts are estimates, not guarantees."))
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()


# ================================================================== Excel
def _style_sheet(ws, percent_columns: list[str], number_columns: list[str]) -> None:
    header_fill = PatternFill("solid", start_color="1E3A8A")
    headers = [c.value for c in ws[1]]
    for cell in ws[1]:
        cell.font = Font(name="Arial", bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for idx, name in enumerate(headers, start=1):
        letter = get_column_letter(idx)
        ws.column_dimensions[letter].width = max(12, min(40, len(str(name)) + 4))
        fmt = "0.0%" if name in percent_columns else ("#,##0.00" if name in number_columns else None)
        for row in ws.iter_rows(min_row=2, min_col=idx, max_col=idx):
            for cell in row:
                cell.font = Font(name="Arial")
                if fmt:
                    cell.number_format = fmt
    ws.freeze_panes = "A2"


def _margins_to_fractions(frame: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Excel shows % columns correctly when stored as fractions (42.0 -> 0.42 with a % format)."""
    out = frame.copy()
    margin_cols = [c for c in out.columns if "Margin" in c]
    for col in margin_cols:
        out[col] = out[col] / 100
    return out, margin_cols


def generate_excel_report(df: pd.DataFrame, forecast: Optional[ForecastResult],
                          company_name: str, is_simulated: bool) -> bytes:
    """Excel workbook with analysed data, variance analysis and forecast results (values, not formulas)."""
    monthly = get_monthly_performance(df).drop(columns=["Month_Date"])
    variance = build_variance_table(df).drop(columns=["Metric_Key"])
    kpis_actual, kpis_budget = calculate_kpis(df, "Actual"), calculate_kpis(df, "Budget")
    kpi_table = pd.DataFrame({
        "KPI": [METRICS[k].label for k in kpis_actual],
        "Budget": [kpis_budget[k] for k in kpis_actual],
        "Actual": [kpis_actual[k] for k in kpis_actual],
    })
    kpi_table["Note"] = ["" if kpis_actual[k] is not None else "Not calculable: inputs missing in data"
                         for k in kpis_actual]

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        notes = pd.DataFrame({"FinSight AI export": [
            f"Company: {company_name}",
            f"Reporting period: {get_period_text(df)}",
            "Amounts are in Rs. Lakhs unless a column is a margin (%).",
            "SIMULATED DATA - not real company financial information." if is_simulated else "Data supplied by the user.",
            "All numbers are values calculated by FinSight AI's Python engine (not live Excel formulas).",
            "Gross Profit = Revenue - COGS; Gross Margin = GP / Revenue; EBITDA = GP - SG&A - R&D.",
            "Variance = Actual - Budget. Margin variances are in percentage points.",
            "FORECAST rows are statistical estimates, not guarantees.",
            f"Generated {datetime.now():%d %b %Y %H:%M}",
        ]})
        notes.to_excel(writer, sheet_name="Notes", index=False)

        kpi_out = kpi_table.copy()
        kpi_out.to_excel(writer, sheet_name="KPI Summary", index=False)

        monthly_out, monthly_pct = _margins_to_fractions(monthly)
        monthly_out.to_excel(writer, sheet_name="Monthly Analysis", index=False)
        variance.to_excel(writer, sheet_name="Variance Analysis", index=False)

        forecast_pct: list[str] = []
        if forecast is not None:
            combined = combine_history_and_forecast(forecast).drop(columns=["Month_Date"])
            combined = combined[["Month", "Type", "Revenue", "COGS", "Gross_Profit", "Gross_Margin",
                                 "SGA", "RD", "EBITDA", "EBITDA_Margin"]]
            combined, forecast_pct = _margins_to_fractions(combined)
            combined.to_excel(writer, sheet_name="Forecast", index=False)
            start = len(combined) + 3
            assumptions = pd.DataFrame({"Forecast assumptions and cautions": forecast.assumptions + forecast.warnings})
            assumptions.to_excel(writer, sheet_name="Forecast", index=False, startrow=start)

        book = writer.book
        _style_sheet(book["Notes"], [], [])
        book["Notes"].column_dimensions["A"].width = 100
        numeric = [c for c in kpi_table.columns if c in ("Budget", "Actual")]
        _style_sheet(book["KPI Summary"], [], numeric)
        book["KPI Summary"].column_dimensions["A"].width = 24
        book["KPI Summary"].column_dimensions["D"].width = 40
        _style_sheet(book["Monthly Analysis"], monthly_pct,
                     [c for c in monthly_out.columns if c != "Month" and c not in monthly_pct])
        _style_sheet(book["Variance Analysis"], [], ["Budget", "Actual", "Variance", "Variance_Pct"])
        if forecast is not None:
            ws = book["Forecast"]
            _style_sheet(ws, forecast_pct, [c for c in combined.columns if c not in ("Month", "Type") and c not in forecast_pct])
            amber = PatternFill("solid", start_color="FEF3C7")
            for row in ws.iter_rows(min_row=2, max_row=len(combined) + 1):
                if row[1].value == "Forecast":
                    for cell in row:
                        cell.fill = amber            # forecast rows are shaded
            hdr = ws.cell(row=start + 1, column=1)
            hdr.font = Font(name="Arial", bold=True)
            ws.column_dimensions["A"].width = 18
    return buffer.getvalue()
