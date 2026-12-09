"""Reading Excel files and providing the simulated sample dataset."""
from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from modules.data_validation import ValidationResult, validate_dataframe
from utils.config import REQUIRED_COLUMNS, SAMPLE_DATA_PATH, SAMPLE_SHEET_NAME


class DataLoadError(Exception):
    """Raised with a friendly message when an Excel file cannot be read."""


# ---------------------------------------------------------------- reading
def _rewind(file) -> None:
    if hasattr(file, "seek"):
        file.seek(0)


def list_excel_sheets(file) -> list[str]:
    """Return the worksheet names in an Excel file (path or uploaded file object)."""
    try:
        _rewind(file)
        with pd.ExcelFile(file) as workbook:
            names = list(workbook.sheet_names)
        _rewind(file)
        return names
    except ImportError as exc:
        raise DataLoadError(
            "A required Excel reader is not installed (for old .xls files install 'xlrd': "
            "pip install xlrd). Details: " + str(exc)) from exc
    except Exception as exc:  # corrupt file, wrong format, password protected, ...
        raise DataLoadError("The file could not be opened as an Excel workbook. Please check that it is a "
                            "valid, non-password-protected .xlsx or .xls file. Details: " + str(exc)) from exc


def read_excel_sheet(file, sheet_name: str) -> pd.DataFrame:
    """Read one worksheet into a DataFrame (header = first row)."""
    try:
        _rewind(file)
        frame = pd.read_excel(file, sheet_name=sheet_name)
        _rewind(file)
        return frame
    except Exception as exc:
        raise DataLoadError(f"Could not read worksheet '{sheet_name}': {exc}") from exc


def load_and_validate(file, sheet_name: str) -> tuple[pd.DataFrame, ValidationResult]:
    """Read a worksheet and validate it. Returns (raw preview, validation result)."""
    raw = read_excel_sheet(file, sheet_name)
    return raw, validate_dataframe(raw)


# ---------------------------------------------------------------- sample data
def create_sample_dataframe() -> pd.DataFrame:
    """Simulated data for the fictional company ABC Technologies Pvt. Ltd. (₹ Lakhs)."""
    return pd.DataFrame({
        "Month":          ["Jan 2026", "Feb 2026", "Mar 2026"],
        "Revenue_Budget": [105, 112, 120],
        "Revenue_Actual": [100, 108, 115],
        "COGS_Budget":    [60, 64, 68],
        "COGS_Actual":    [58, 64, 72],
        "SGA_Budget":     [18, 19, 20],
        "SGA_Actual":     [18, 19, 21],
        "RD_Budget":      [5, 5.5, 6],
        "RD_Actual":      [5, 5.5, 6],
    })[REQUIRED_COLUMNS]


def _build_sample_workbook() -> Workbook:
    """Build the sample/template workbook. Blue text = values the user types in."""
    font_name = "Arial"
    wb = Workbook()
    ws = wb.active
    ws.title = SAMPLE_SHEET_NAME

    header_font = Font(name=font_name, bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", start_color="1E3A8A")
    input_font = Font(name=font_name, color="0000FF")          # blue = hard-coded input

    frame = create_sample_dataframe()
    for col_idx, name in enumerate(frame.columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=name)
        cell.font, cell.fill = header_font, header_fill
        cell.alignment = Alignment(horizontal="center")
        ws.column_dimensions[get_column_letter(col_idx)].width = 16
    for row_idx, record in enumerate(frame.itertuples(index=False), start=2):
        for col_idx, value in enumerate(record, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.font = input_font
            if col_idx > 1:
                cell.number_format = "#,##0.0"
    ws.freeze_panes = "A2"

    info = wb.create_sheet("Instructions")
    info.column_dimensions["A"].width = 120
    lines = [
        ("SIMULATED DATA - NOT REAL COMPANY FINANCIAL INFORMATION", True),
        ("Company: ABC Technologies Pvt. Ltd. (fictional IT services company)", False),
        ("Currency / unit: Indian Rupees (₹), in Lakhs. Period: Jan 2026 - Mar 2026.", False),
        ("", False),
        ("How to use this template", True),
        ("1. Keep the headings in row 1 of the 'Financial Data' sheet exactly as they are.", False),
        ("2. Replace the blue example values with your own numbers - one row per month, amounts in Lakhs.", False),
        ("3. Month can be text like 'Jan 2026' or a real Excel date. Each month must appear only once.", False),
        ("4. Do not leave cells empty - type 0 if the true value is zero.", False),
        ("5. Optional extra columns (Depreciation_Actual, Interest_Actual, Tax_Actual and the _Budget "
         "versions) enable Net Profit.", False),
        ("", False),
        ("Legend: blue text = input values you can edit.", False),
        ("Column meanings: COGS = Cost of Sales, SGA = Selling, General & Administrative, RD = Research & Development.",
         False),
    ]
    for r, (text, bold) in enumerate(lines, start=1):
        cell = info.cell(row=r, column=1, value=text)
        cell.font = Font(name=font_name, bold=bold, color="B91C1C" if r == 1 else "000000")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    return wb


def create_sample_excel_file(path: Path = SAMPLE_DATA_PATH) -> Path:
    """Write the sample workbook to disk (creating the folder if needed)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    _build_sample_workbook().save(path)
    return path


def get_sample_excel_bytes() -> bytes:
    """Sample workbook as bytes, for the 'Download sample template' button."""
    buffer = io.BytesIO()
    _build_sample_workbook().save(buffer)
    return buffer.getvalue()


def load_sample_data() -> pd.DataFrame:
    """Load + validate the bundled sample dataset (regenerating the file if it is missing)."""
    if not Path(SAMPLE_DATA_PATH).exists():
        create_sample_excel_file(SAMPLE_DATA_PATH)
    _, result = load_and_validate(SAMPLE_DATA_PATH, SAMPLE_SHEET_NAME)
    if not result.is_valid or result.data is None:
        raise DataLoadError("The bundled sample file is invalid: " + " ".join(result.errors))
    return result.data
