"""Curated FRED series IDs used as macro features."""

from __future__ import annotations

# Rates & yields — the core macro driver of FX.
FRED_SERIES_RATES: dict[str, str] = {
    "DGS2": "US 2-Year Treasury yield",
    "DGS10": "US 10-Year Treasury yield",
    "DFF": "Effective Federal Funds Rate",
    "ECBDFR": "ECB Deposit Facility Rate",
    "IRSTCB01GBM156N": "UK Bank Rate",
    "IRSTCB01JPM156N": "Japan policy rate",
}

# Inflation & growth surprises drive central bank reaction functions.
FRED_SERIES_MACRO_GROWTH: dict[str, str] = {
    "CPIAUCSL": "US Headline CPI",
    "CPILFESL": "US Core CPI",
    "PCEPILFE": "US Core PCE",
    "PAYEMS": "US Non-Farm Payrolls",
    "UNRATE": "US Unemployment Rate",
    "GDP": "US Nominal GDP",
    "INDPRO": "US Industrial Production",
}

# Risk-on / risk-off proxies.
FRED_SERIES_MACRO_RISK: dict[str, str] = {
    "VIXCLS": "CBOE Volatility Index (VIX)",
    "DTWEXBGS": "Trade-Weighted USD Broad Index",
    "T10Y2Y": "10y-2y Treasury spread",
}

FRED_SERIES_MACRO: dict[str, str] = {
    **FRED_SERIES_RATES,
    **FRED_SERIES_MACRO_GROWTH,
    **FRED_SERIES_MACRO_RISK,
}
