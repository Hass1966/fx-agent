from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fx_agent.constants import Session
from fx_agent.features.price_features import (
    add_all_price_features,
    add_atr,
    add_rsi,
    dominant_session_for_ts,
)


def _sample_panel(n: int = 100) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    closes = 1.0 + np.cumsum(rng.normal(0, 0.005, size=n))
    ts = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame(
        {
            "open": closes - 0.0005,
            "high": closes + 0.001,
            "low": closes - 0.001,
            "close": closes,
            "volume": rng.integers(100, 1000, size=n),
        },
        index=ts,
    )


@pytest.mark.unit
def test_atr_returns_positive():
    df = add_atr(_sample_panel(), 14)
    assert (df["atr_14"].dropna() > 0).all()


@pytest.mark.unit
def test_rsi_bounds():
    df = add_rsi(_sample_panel(), 14)
    rsi = df["rsi_14"].dropna()
    assert (rsi.between(0, 100)).all()


@pytest.mark.unit
def test_add_all_price_features_no_nan_explosion():
    df = add_all_price_features(_sample_panel(200))
    # warmup window allowed at the top, but after 60 rows we should have data
    assert df.iloc[60:].notna().mean().mean() > 0.8


@pytest.mark.unit
def test_session_classification():
    london = dominant_session_for_ts(pd.Timestamp("2024-06-01 10:00:00", tz="UTC"))
    ny = dominant_session_for_ts(pd.Timestamp("2024-06-01 17:00:00", tz="UTC"))
    tokyo = dominant_session_for_ts(pd.Timestamp("2024-06-01 02:00:00", tz="UTC"))
    assert london == Session.LONDON
    assert ny == Session.NEW_YORK
    assert tokyo == Session.TOKYO
