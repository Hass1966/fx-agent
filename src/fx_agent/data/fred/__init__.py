"""FRED (St Louis Fed) data API client."""

from __future__ import annotations

from .client import FREDClient
from .series import FRED_SERIES_MACRO

__all__ = ["FRED_SERIES_MACRO", "FREDClient"]
