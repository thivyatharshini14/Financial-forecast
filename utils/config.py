"""
Central configuration for FinSight AI.

Everything that might change between machines (API key, model name) is read
from environment variables / the .env file, never hard-coded.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Load variables from a local ".env" file (does nothing if the file is missing).
load_dotenv(BASE_DIR / ".env")

# ---------------------------------------------------------------- App identity
APP_NAME = "FinSight AI"
APP_TAGLINE = "AI-powered FP&A assistant"

# ---------------------------------------------------------------- Units
CURRENCY_SYMBOL = "₹"          # Indian Rupee
UNIT_LABEL = "Lakhs"            # 1 Lakh = 100,000
UNIT_DESCRIPTION = "INR Lakhs"  # used in text sent to the AI model

# ---------------------------------------------------------------- Sample data
SAMPLE_COMPANY_NAME = "ABC Technologies Pvt. Ltd."
SAMPLE_DATA_PATH = BASE_DIR / "data" / "sample_financial_data.xlsx"
SAMPLE_SHEET_NAME = "Financial Data"

# ---------------------------------------------------------------- Excel columns
REQUIRED_COLUMNS = [
    "Month",
    "Revenue_Budget", "Revenue_Actual",
    "COGS_Budget", "COGS_Actual",
    "SGA_Budget", "SGA_Actual",
    "RD_Budget", "RD_Actual",
]

# Optional columns. If Depreciation, Interest and Tax are all present for a
# basis (Budget or Actual), Net Profit can be calculated for that basis.
OPTIONAL_COLUMNS = [
    "Depreciation_Budget", "Depreciation_Actual",
    "Interest_Budget", "Interest_Actual",
    "Tax_Budget", "Tax_Actual",
]

DEFAULT_FORECAST_PERIODS = 3

_PLACEHOLDER_KEYS = {"", "your_api_key_here", "your-api-key-here", "sk-ant-xxxxx", "sk-ant-..."}
DEFAULT_MODEL = "claude-sonnet-5-5"


@dataclass(frozen=True)
class Settings:
    """Runtime settings read from environment variables."""

    anthropic_api_key: str
    anthropic_model: str
    max_tokens: int
    request_timeout: float

    @property
    def has_api_key(self) -> bool:
        return bool(self.anthropic_api_key)


def _read_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def get_settings() -> Settings:
    """Read settings fresh from the environment (so .env edits are respected after restart)."""
    key = (os.getenv("ANTHROPIC_API_KEY") or "").strip().strip('"').strip("'")
    if key.lower() in _PLACEHOLDER_KEYS:
        key = ""
    model = (os.getenv("ANTHROPIC_MODEL") or "").strip() or DEFAULT_MODEL
    return Settings(
        anthropic_api_key=key,
        anthropic_model=model,
        max_tokens=_read_int("ANTHROPIC_MAX_TOKENS", 2000),
        request_timeout=float(_read_int("ANTHROPIC_TIMEOUT_SECONDS", 60)),
    )
