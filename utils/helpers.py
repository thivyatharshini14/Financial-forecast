"""Small, reusable helper functions (formatting, safe maths, month handling)."""
from __future__ import annotations

import math
import re
from typing import Any

import numpy as np
import pandas as pd

from utils.config import CURRENCY_SYMBOL

# Month names are defined here (not taken from the `calendar` module) so the app
# behaves the same on computers set to any language.
MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTH_FULL = ("January", "February", "March", "April", "May", "June", "July",
              "August", "September", "October", "November", "December")

# word -> month number (1-12)
MONTH_TOKENS: dict[str, int] = {}
for _i, (_abbr, _full) in enumerate(zip(MONTH_ABBR, MONTH_FULL), start=1):
    MONTH_TOKENS[_abbr.lower()] = _i
    MONTH_TOKENS[_full.lower()] = _i
MONTH_TOKENS["sept"] = 9


# ------------------------------------------------------------------ safe maths
def is_missing(value: Any) -> bool:
    """True for None / NaN / pandas NA. Never raises."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def safe_divide(numerator: Any, denominator: Any) -> float:
    """numerator / denominator, or NaN if either is missing or the denominator is zero."""
    if is_missing(numerator) or is_missing(denominator) or denominator == 0:
        return float("nan")
    return float(numerator) / float(denominator)


def safe_divide_series(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    """Element-wise division that gives NaN (not an error / infinity) where the denominator is 0."""
    return numerator / denominator.where(denominator != 0)


# ------------------------------------------------------------------ formatting
def format_lakhs(value: Any, decimals: int = 2) -> str:
    """e.g. 1234.5 -> '₹1,234.50 L' ; negative -> '-₹5.00 L'."""
    if is_missing(value):
        return "N/A"
    sign = "-" if value < 0 else ""
    return f"{sign}{CURRENCY_SYMBOL}{abs(value):,.{decimals}f} L"


def format_signed_lakhs(value: Any, decimals: int = 2) -> str:
    """Like format_lakhs but always shows + or - (used for variances)."""
    if is_missing(value):
        return "N/A"
    sign = "-" if value < 0 else "+"
    return f"{sign}{CURRENCY_SYMBOL}{abs(value):,.{decimals}f} L"


def format_pct(value: Any, decimals: int = 1, signed: bool = False) -> str:
    if is_missing(value):
        return "N/A"
    return f"{value:+.{decimals}f}%" if signed else f"{value:.{decimals}f}%"


def format_pp(value: Any, decimals: int = 1) -> str:
    """Percentage-point difference, e.g. '-2.5 pp'."""
    if is_missing(value):
        return "N/A"
    return f"{value:+.{decimals}f} pp"


# ------------------------------------------------------------------ months
def month_label(timestamp: Any) -> str:
    """Timestamp -> 'Jan 2026' (locale independent)."""
    ts = pd.Timestamp(timestamp)
    return f"{MONTH_ABBR[ts.month - 1]} {ts.year}"


def _label_to_month_year(label: str) -> tuple[int, int] | None:
    parts = str(label).split()
    if len(parts) != 2:
        return None
    month = MONTH_TOKENS.get(parts[0].lower())
    try:
        year = int(parts[1])
    except ValueError:
        return None
    return (month, year) if month else None


def find_months_in_text(text: str, labels: list[str]) -> list[str]:
    """
    Find which of `labels` (like 'Mar 2026') are mentioned in free text such as
    'What is our revenue in March?'. If the text also contains a year, it must match.
    """
    lowered = str(text).lower()
    mentioned = {num for token, num in MONTH_TOKENS.items() if re.search(rf"\b{token}\b", lowered)}
    years = {int(y) for y in re.findall(r"\b(20\d{2})\b", lowered)}
    found = []
    for label in labels:
        parsed = _label_to_month_year(label)
        if not parsed:
            continue
        month, year = parsed
        if month in mentioned and (not years or year in years):
            found.append(label)
    return found


def mentions_any_month(text: str) -> bool:
    """True if the text contains any month name (e.g. 'July', 'Mar')."""
    lowered = str(text).lower()
    return any(re.search(rf"\b{token}\b", lowered) for token in MONTH_TOKENS)


# ------------------------------------------------------------------ JSON
def to_jsonable(obj: Any) -> Any:
    """Convert pandas / numpy objects into plain JSON-safe Python values (NaN -> None)."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, pd.DataFrame):
        return to_jsonable(obj.to_dict(orient="records"))
    if isinstance(obj, pd.Series):
        return to_jsonable(obj.to_dict())
    if isinstance(obj, pd.Timestamp):
        return obj.strftime("%Y-%m-%d")
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        value = float(obj)
        return None if (math.isnan(value) or math.isinf(value)) else round(value, 4)
    if isinstance(obj, str):
        return obj
    return str(obj)
