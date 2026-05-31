from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fx_agent.strategy import (
    BaselineCombiner,
    CarryStrategy,
    TrendStrategy,
    ValueStrategy,
)
from fx_agent.strategy.base import clip_signal


@pytest.fixture
def panel() -> pd.DataFrame:
    rng = np.random.default_rng(0)
    n = 400
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    # synthetic random walk for `close`
    closes = 1.10 + np.cumsum(rng.normal(0, 0.003, size=n))
    return pd.DataFrame(
        {
            "open": closes,
            "high": closes + 0.001,
            "low": closes - 0.001,
            "close": closes,
            "volume": np.ones(n, dtype=int) * 1000,
            "rate_diff": np.linspace(-1.0, 1.5, n),   # smoothly moves quote→base yield
            "rate_diff_z": np.linspace(-2.0, 2.0, n),  # spans full gate
        },
        index=idx,
    )


@pytest.mark.unit
def test_clip_signal_handles_nans_and_inf():
    s = pd.Series([0.5, np.nan, np.inf, -np.inf, 2.0, -2.0])
    out = clip_signal(s)
    assert out.tolist() == [0.5, 0.0, 0.0, 0.0, 1.0, -1.0]


@pytest.mark.unit
def test_carry_sign_follows_rate_diff(panel: pd.DataFrame):
    sig = CarryStrategy()(panel)
    # Where rate_diff_z is solidly positive (above gate_z_high=1.0), signal must be > 0
    assert (sig[panel["rate_diff_z"] > 1.2] >= 0).all()
    # And solidly negative on the other side
    assert (sig[panel["rate_diff_z"] < -1.2] <= 0).all()


@pytest.mark.unit
def test_carry_in_bounds(panel: pd.DataFrame):
    sig = CarryStrategy()(panel)
    assert sig.between(-1.0, 1.0).all()


@pytest.mark.unit
def test_carry_gate_zeros_neutral_zone():
    # With rate_diff_z entirely inside ±0.4, the gate should kill the signal
    idx = pd.date_range("2024-01-01", periods=300, freq="D", tz="UTC")
    panel = pd.DataFrame(
        {"close": 1.0, "rate_diff_z": [0.3] * 300, "rate_diff": [0.5] * 300},
        index=idx,
    )
    sig = CarryStrategy()(panel)
    assert (sig.abs() < 1e-9).all()


@pytest.mark.unit
def test_trend_sign_follows_persistent_drift():
    # Construct a strictly rising path → trend score should end positive
    n = 400
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    closes = np.linspace(1.00, 1.20, n)
    panel = pd.DataFrame({"close": closes}, index=idx)
    sig = TrendStrategy()(panel)
    # The last value (where we have full 252+21 history) should be > 0
    assert sig.iloc[-1] > 0
    # And a falling path produces a negative signal at the end
    panel_down = pd.DataFrame({"close": closes[::-1]}, index=idx)
    sig_down = TrendStrategy()(panel_down)
    assert sig_down.iloc[-1] < 0


@pytest.mark.unit
def test_value_strategy_is_zero(panel: pd.DataFrame):
    out = ValueStrategy()(panel)
    assert (out == 0.0).all()


@pytest.mark.unit
def test_baseline_combiner_weights_clip(panel: pd.DataFrame):
    base = BaselineCombiner(
        [CarryStrategy(), TrendStrategy(), ValueStrategy()]
    )(panel)
    assert base.between(-1.0, 1.0).all()
    # No NaN/inf leakage
    assert base.isna().sum() == 0


@pytest.mark.unit
def test_baseline_is_weighted_blend(panel: pd.DataFrame):
    carry = CarryStrategy()(panel)
    trend = TrendStrategy()(panel)
    base = BaselineCombiner(
        [CarryStrategy(), TrendStrategy(), ValueStrategy()]
    )(panel)
    # Equal-weighted: base should be (carry + trend) / 2 within numerical tolerance
    expected = (carry + trend) / 2
    diff = (base - expected).abs().max()
    assert diff < 1e-9
