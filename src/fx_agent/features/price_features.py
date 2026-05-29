"""Price-derived features.

All features are computed on the *daily* close panel; the resulting
DataFrame is indexed by date. Naming convention: snake_case, lookback
window (or `lag`) baked into the column name so downstream code stays
self-documenting.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..constants import Session


# --------------------------------------------------------------------------
# returns & momentum
# --------------------------------------------------------------------------
def add_returns(df: pd.DataFrame, *, periods: tuple[int, ...] = (1, 5, 20)) -> pd.DataFrame:
    out = df.copy()
    for p in periods:
        out[f"ret_{p}"] = out["close"].pct_change(p)
        out[f"log_ret_{p}"] = np.log1p(out[f"ret_{p}"])
    return out


# --------------------------------------------------------------------------
# volatility & range
# --------------------------------------------------------------------------
def add_volatility(df: pd.DataFrame, *, windows: tuple[int, ...] = (5, 20, 60)) -> pd.DataFrame:
    out = df.copy()
    for w in windows:
        out[f"vol_{w}"] = out["close"].pct_change().rolling(w).std() * np.sqrt(252)
    return out


def add_atr(df: pd.DataFrame, window: int = 14) -> pd.DataFrame:
    out = df.copy()
    high_low = out["high"] - out["low"]
    high_close = (out["high"] - out["close"].shift()).abs()
    low_close = (out["low"] - out["close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    out[f"atr_{window}"] = tr.rolling(window).mean()
    out[f"atr_{window}_pct"] = out[f"atr_{window}"] / out["close"]
    return out


# --------------------------------------------------------------------------
# momentum oscillators
# --------------------------------------------------------------------------
def add_rsi(df: pd.DataFrame, window: int = 14) -> pd.DataFrame:
    out = df.copy()
    delta = out["close"].diff()
    gain = delta.clip(lower=0).rolling(window).mean()
    loss = (-delta.clip(upper=0)).rolling(window).mean()
    rs = gain / loss.replace(0, np.nan)
    out[f"rsi_{window}"] = 100 - 100 / (1 + rs)
    return out


def add_macd(
    df: pd.DataFrame,
    *,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> pd.DataFrame:
    out = df.copy()
    ema_fast = out["close"].ewm(span=fast, adjust=False).mean()
    ema_slow = out["close"].ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    sig = macd.ewm(span=signal, adjust=False).mean()
    out["macd"] = macd
    out["macd_signal"] = sig
    out["macd_hist"] = macd - sig
    return out


# --------------------------------------------------------------------------
# sessions / calendar
# --------------------------------------------------------------------------
def add_session_flags(df: pd.DataFrame) -> pd.DataFrame:
    """For daily bars all four sessions are touched — this is mostly useful
    when we extend to intraday. We compute a 'dominant session' based on
    the UTC hour of the bar timestamp for the sake of future-proofing."""
    out = df.copy()
    hours = pd.to_datetime(out.index).hour
    out["session_sydney"] = ((hours >= 21) | (hours < 6)).astype(int)
    out["session_tokyo"] = ((hours >= 0) & (hours < 9)).astype(int)
    out["session_london"] = ((hours >= 7) & (hours < 16)).astype(int)
    out["session_newyork"] = ((hours >= 12) & (hours < 21)).astype(int)
    return out


# --------------------------------------------------------------------------
# composite — apply everything
# --------------------------------------------------------------------------
def add_all_price_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df
    out = add_returns(out)
    out = add_volatility(out)
    out = add_atr(out)
    out = add_rsi(out)
    out = add_macd(out)
    out = add_session_flags(out)
    return out


def dominant_session_for_ts(ts: pd.Timestamp) -> Session:
    h = ts.hour
    if 7 <= h < 16:
        return Session.LONDON
    if 12 <= h < 21:
        return Session.NEW_YORK
    if 0 <= h < 9:
        return Session.TOKYO
    return Session.SYDNEY
