"""
Validation of uploaded financial data.

Rule: invalid or incomplete data is NEVER silently ignored or "fixed".
Problems are reported in plain English, with Excel row numbers, so the user
can correct the file. Blocking problems are "errors"; non-blocking ones are
"warnings".
"""
from __future__ import annotations

import re
import warnings as _warnings
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

import pandas as pd

from utils.config import OPTIONAL_COLUMNS, REQUIRED_COLUMNS
from utils.helpers import MONTH_TOKENS, is_missing, month_label


@dataclass
class ValidationResult:
    is_valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    data: Optional[pd.DataFrame] = None   # cleaned data, only when is_valid


# ---------------------------------------------------------------- column names
def _normalise_name(name: object) -> str:
    """'SG&A Budget' / 'sga-budget' / 'SGA_Budget ' -> 'sga_budget'."""
    text = str(name).strip().lower().replace("&", "")
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def _build_column_lookup() -> dict[str, str]:
    lookup = {_normalise_name(c): c for c in REQUIRED_COLUMNS + OPTIONAL_COLUMNS}
    # A few friendly alternative headings people commonly use.
    aliases = {
        "cost_of_sales_budget": "COGS_Budget", "cost_of_sales_actual": "COGS_Actual",
        "cogs_budget": "COGS_Budget", "cogs_actual": "COGS_Actual",
        "sg_a_budget": "SGA_Budget", "sg_a_actual": "SGA_Actual",
        "r_d_budget": "RD_Budget", "r_d_actual": "RD_Actual",
        "depreciation_and_amortization_budget": "Depreciation_Budget",
        "depreciation_and_amortization_actual": "Depreciation_Actual",
    }
    lookup.update(aliases)
    return lookup


_COLUMN_LOOKUP = _build_column_lookup()


# ---------------------------------------------------------------- month parsing
def parse_month(value: object) -> pd.Timestamp:
    """
    Convert a cell into the first day of its month. Accepts Excel dates and text such as
    'Jan 2026', 'January 2026', 'Jan-26', '2026-01', '01/2026'. Returns NaT if not recognised.
    """
    if is_missing(value):
        return pd.NaT
    if isinstance(value, (pd.Timestamp, datetime, date)):
        ts = pd.Timestamp(value)
        return pd.Timestamp(year=ts.year, month=ts.month, day=1)

    text = str(value).strip()
    match = re.match(r"^([A-Za-z]+)[\s\-/\.,]*(\d{2}|\d{4})$", text)       # Jan 2026, Jan-26
    if match:
        month = MONTH_TOKENS.get(match.group(1).lower())
        year = int(match.group(2))
        if month:
            year = year + 2000 if year < 100 else year
            return pd.Timestamp(year=year, month=month, day=1)
    match = re.match(r"^(\d{4})[\-/](\d{1,2})$", text)                      # 2026-01
    if match and 1 <= int(match.group(2)) <= 12:
        return pd.Timestamp(year=int(match.group(1)), month=int(match.group(2)), day=1)
    match = re.match(r"^(\d{1,2})[\-/](\d{4})$", text)                      # 01/2026
    if match and 1 <= int(match.group(1)) <= 12:
        return pd.Timestamp(year=int(match.group(2)), month=int(match.group(1)), day=1)
    if re.match(r"^\d{4}[\-/]\d{1,2}[\-/]\d{1,2}", text):                   # 2026-01-15 (full date)
        with _warnings.catch_warnings():
            _warnings.simplefilter("ignore")
            ts = pd.to_datetime(text, errors="coerce")
        if not pd.isna(ts):
            return pd.Timestamp(year=ts.year, month=ts.month, day=1)
    return pd.NaT


def _rows_text(rows: list[int], limit: int = 10) -> str:
    shown = ", ".join(str(r) for r in rows[:limit])
    extra = len(rows) - limit
    return shown + (f" (and {extra} more)" if extra > 0 else "")


# ---------------------------------------------------------------- main function
def validate_dataframe(raw: Optional[pd.DataFrame]) -> ValidationResult:
    """Validate a DataFrame read from Excel and return cleaned data or readable problems."""
    errors: list[str] = []
    warns: list[str] = []

    if raw is None or raw.shape[1] == 0 or len(raw) == 0:
        return ValidationResult(False, ["The selected worksheet is empty. Please choose another "
                                        "worksheet or upload a file that contains data."])

    df = raw.reset_index(drop=True).copy()

    # ---- 1. Identify columns -------------------------------------------------
    rename_map: dict = {}
    claimed: dict[str, str] = {}
    unused: list[str] = []
    for col in df.columns:
        canonical = _COLUMN_LOOKUP.get(_normalise_name(col))
        if canonical is None:
            if not str(col).startswith("Unnamed"):
                unused.append(str(col))
            continue
        if canonical in claimed:
            errors.append(f"The column '{canonical}' appears more than once "
                          f"(as '{claimed[canonical]}' and '{col}'). Please keep only one.")
        else:
            claimed[canonical] = str(col)
            rename_map[col] = canonical
    if errors:
        return ValidationResult(False, errors)

    df = df[list(rename_map.keys())].rename(columns=rename_map)

    missing_cols = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing_cols:
        errors.append(
            "Required column(s) missing: " + ", ".join(missing_cols) + ". "
            "Row 1 of the worksheet must contain these headings: " + ", ".join(REQUIRED_COLUMNS) + ". "
            "Download the sample template to see the expected layout.")
        return ValidationResult(False, errors)

    if unused:
        warns.append("These columns are not used by FinSight AI and were ignored: " + ", ".join(unused) + ".")

    # ---- 2. Remove completely empty rows (reported, not silent) ---------------
    excel_rows = pd.Series(df.index + 2, index=df.index)   # Excel row = index + 2 (row 1 is the header)
    empty_mask = df.isna().all(axis=1)
    if empty_mask.any():
        warns.append("Ignored completely empty row(s) at Excel row(s): "
                     + _rows_text(excel_rows[empty_mask].tolist()) + ".")
        df = df[~empty_mask]
        excel_rows = excel_rows[~empty_mask]
    if df.empty:
        return ValidationResult(False, ["The worksheet has headings but no data rows."], warns)

    # ---- 3. Months -----------------------------------------------------------
    parsed_months = df["Month"].apply(parse_month)
    parsed_months = pd.to_datetime(parsed_months)
    bad_month = parsed_months.isna()
    if bad_month.any():
        details = "; ".join(f"row {excel_rows[i]}: '{df.at[i, 'Month']}'" for i in df.index[bad_month][:10])
        errors.append("Some Month values could not be recognised (" + details + "). "
                      "Please use a format such as 'Jan 2026' or a real Excel date.")
    dup = parsed_months.duplicated(keep=False) & ~bad_month
    if dup.any():
        names = sorted({month_label(m) for m in parsed_months[dup]})
        errors.append("The same month appears more than once: " + ", ".join(names)
                      + ". Each month must have exactly one row.")

    # ---- 4. Numbers ----------------------------------------------------------
    numeric_cols = [c for c in REQUIRED_COLUMNS if c != "Month"]
    optional_present = [c for c in OPTIONAL_COLUMNS if c in df.columns]
    converted: dict[str, pd.Series] = {}

    for col in numeric_cols + optional_present:
        is_optional = col in optional_present
        original = df[col]
        numbers = pd.to_numeric(original, errors="coerce")
        numbers = numbers.where(~numbers.isin([float("inf"), float("-inf")]))
        blank = original.isna()
        not_numeric = numbers.isna() & ~blank
        problems = []
        if blank.any():
            problems.append(f"is empty at Excel row(s) {_rows_text(excel_rows[blank].tolist())}")
        if not_numeric.any():
            samples = ", ".join(f"'{original[i]}' (row {excel_rows[i]})" for i in df.index[not_numeric][:5])
            problems.append(f"contains text instead of numbers: {samples}")
        if problems:
            message = f"Column '{col}' " + " and ".join(problems) + "."
            if is_optional:
                warns.append(message + " This optional column was ignored, so Net Profit may be unavailable.")
            else:
                errors.append(message + " Please enter a number (use 0 if the true value is zero).")
            continue
        converted[col] = numbers.astype(float)

    if errors:
        return ValidationResult(False, errors, warns)

    # ---- 5. Non-blocking sanity checks ----------------------------------------
    for col in numeric_cols:
        negative = converted[col] < 0
        if negative.any():
            warns.append(f"Column '{col}' has negative value(s) at Excel row(s) "
                         f"{_rows_text(excel_rows[negative].tolist())}. Please check they are intended.")
    for col in ("Revenue_Actual", "Revenue_Budget"):
        zero = converted[col] == 0
        if zero.any():
            warns.append(f"'{col}' is zero at Excel row(s) {_rows_text(excel_rows[zero].tolist())}. "
                         "Margins and % variances cannot be calculated for those months (shown as N/A).")
    for col in [c for c in numeric_cols if c.endswith("_Budget") and c != "Revenue_Budget"]:
        zero = converted[col] == 0
        if zero.any():
            warns.append(f"'{col}' is zero in some months, so % variance will show N/A for those months.")

    # ---- 6. Build the clean table -----------------------------------------------
    clean = pd.DataFrame({
        "Month": parsed_months.apply(month_label),
        "Month_Date": parsed_months,
    }, index=df.index)
    for col in numeric_cols + [c for c in optional_present if c in converted]:
        clean[col] = converted[col]
    clean = clean.sort_values("Month_Date").reset_index(drop=True)

    month_index = clean["Month_Date"].dt.year * 12 + clean["Month_Date"].dt.month
    if len(clean) > 1 and (month_index.diff().dropna() != 1).any():
        warns.append("The months are not consecutive (some months are missing). Trend and forecast "
                     "calculations treat the rows as consecutive periods, so please check the dates.")
    if len(clean) < 3:
        warns.append(f"Only {len(clean)} month(s) of data were found. Forecasts will be very rough "
                     "with so little history.")

    return ValidationResult(True, [], warns, clean)
