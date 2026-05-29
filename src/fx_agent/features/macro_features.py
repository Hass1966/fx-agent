"""Macro features derived from FRED + calendar tables.

Output is keyed by date so it can be merge-asof'd onto the daily price panel.
"""

from __future__ import annotations

import pandas as pd

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY


def build_rate_diff_panel(rates_long: pd.DataFrame) -> pd.DataFrame:
    """Pivot a long-format rates frame ({ts, ccy, value}) into wide.

    `rates_long` is the FRED extract; we map rate series IDs to a currency
    via the table loaded in `data/fred/series.py`.
    """
    if rates_long.empty:
        return pd.DataFrame()
    wide = (
        rates_long.pivot_table(index="ts", columns="ccy", values="value", aggfunc="last")
        .ffill()
        .sort_index()
    )
    return wide


def add_rate_differential(price_df: pd.DataFrame, rate_wide: pd.DataFrame, pair: str) -> pd.DataFrame:
    """Add `rate_diff_base_quote` = base policy rate − quote policy rate.

    This is the canonical 'carry' driver for FX. We use it raw and as a
    z-score over a rolling 1-year window.
    """
    out = price_df.copy()
    base = PAIR_BASE_CCY.get(pair, "USD")
    quote = PAIR_QUOTE_CCY.get(pair, "USD")
    if rate_wide.empty or base not in rate_wide.columns or quote not in rate_wide.columns:
        out["rate_diff"] = 0.0
        out["rate_diff_z"] = 0.0
        return out
    diff = rate_wide[base] - rate_wide[quote]
    diff = diff.reindex(out.index, method="ffill")
    out["rate_diff"] = diff
    out["rate_diff_z"] = (diff - diff.rolling(252, min_periods=20).mean()) / diff.rolling(
        252, min_periods=20
    ).std().replace(0.0, pd.NA)
    out["rate_diff_z"] = out["rate_diff_z"].fillna(0.0)
    return out


def add_surprise_index(price_df: pd.DataFrame, surprises: pd.DataFrame, ccy: str) -> pd.DataFrame:
    """Rolling mean of recent macro surprises for `ccy`.

    A common proxy for the Citi-style economic surprise index without the
    proprietary weights — just normalised surprises averaged over 30 days.
    """
    out = price_df.copy()
    if surprises.empty:
        out[f"surprise_{ccy}"] = 0.0
        return out
    s = surprises[surprises["currency"] == ccy].copy()
    if s.empty:
        out[f"surprise_{ccy}"] = 0.0
        return out
    s["ts"] = pd.to_datetime(s["ts"])
    s = s.set_index("ts").sort_index()
    rolled = s["surprise"].rolling("30D").mean()
    out[f"surprise_{ccy}"] = rolled.reindex(out.index, method="ffill").fillna(0.0)
    return out
