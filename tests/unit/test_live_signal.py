from __future__ import annotations

from contextlib import ExitStack
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from fx_agent.strategy import LiveSignal, get_live_signal
from fx_agent.strategy.live_signal import (
    _evict_if_needed,
    _train_once_predict_tail,
    clear_cache,
)


async def _zero_stance(_ccy, panel):
    return pd.Series(0.0, index=panel.index)


def _patch_db(stack: ExitStack, panel: pd.DataFrame) -> None:
    """Replace load_panel + RAG stance loader so tests don't touch Postgres."""
    stack.enter_context(
        patch("fx_agent.strategy.live_signal.load_panel", return_value=panel)
    )
    stack.enter_context(
        patch("fx_agent.strategy.live_signal._load_stance_series", side_effect=_zero_stance)
    )


def _make_panel(n: int = 400) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    closes = 1.1 + np.cumsum(rng.normal(0, 0.003, size=n))
    # Make the panel look like the real feature_snapshot shape.
    return pd.DataFrame(
        {
            "open": closes, "high": closes + 0.001, "low": closes - 0.001,
            "close": closes, "volume": 1000,
            "rate_diff": np.linspace(-1, 1.5, n),
            "rate_diff_z": np.linspace(-2, 2, n),
            "ret_1": np.r_[0, np.diff(closes) / closes[:-1]],
            "vol_20": pd.Series(closes).pct_change().rolling(20).std().fillna(0).values,
            "atr_14_pct": 0.005,
            # labels
            "label_next_day_direction": np.where(
                rng.normal(0, 0.005, n) > 0, 1, -1
            ),
            "label_next_day_return": rng.normal(0, 0.005, n),
        },
        index=idx,
    )


@pytest.mark.unit
def test_train_once_predict_tail_produces_predictions():
    panel = _make_panel(400)
    prob, conf = _train_once_predict_tail(panel, embargo_days=5, tail_bars=30)
    assert len(prob) == len(panel)
    assert len(conf) == len(panel)
    # The trailing bars must have non-default predictions
    last_30 = conf.iloc[-30:]
    assert (last_30 > 0).sum() >= 5, "expected some non-zero confidence in tail"
    # Probabilities are in [0, 1]
    assert (prob.between(0.0, 1.0)).all()
    assert (conf.between(0.0, 1.0)).all()


@pytest.mark.unit
def test_train_once_predict_tail_short_panel_returns_neutral():
    short = _make_panel(50)
    prob, conf = _train_once_predict_tail(short, embargo_days=5, tail_bars=10)
    # Below the 80-row threshold, returns 0.5/0.0 everywhere
    assert (prob == 0.5).all()
    assert (conf == 0.0).all()


@pytest.mark.unit
def test_train_once_predict_tail_no_labels_returns_neutral():
    panel = _make_panel(400).drop(columns=["label_next_day_direction"])
    prob, conf = _train_once_predict_tail(panel, embargo_days=5, tail_bars=30)
    assert (prob == 0.5).all()
    assert (conf == 0.0).all()


@pytest.mark.unit
async def test_get_live_signal_caches_by_latest_ts():
    """Second call with identical panel must hit cache (no retraining)."""
    panel = _make_panel(400)
    clear_cache()
    with ExitStack() as stack:
        _patch_db(stack, panel)
        s1 = await get_live_signal("EUR_USD")
        s2 = await get_live_signal("EUR_USD")
    assert s1.cached is False
    assert s2.cached is True
    assert s1.score == s2.score
    assert s1.prob_up == s2.prob_up


@pytest.mark.unit
async def test_get_live_signal_invalidates_when_panel_advances():
    base = _make_panel(400)
    bigger = _make_panel(450)
    clear_cache()
    with ExitStack() as stack:
        _patch_db(stack, base)
        first = await get_live_signal("EUR_USD")
    with ExitStack() as stack:
        _patch_db(stack, bigger)
        second = await get_live_signal("EUR_USD")
    assert first.cached is False
    assert second.cached is False  # different latest_ts → cache miss


@pytest.mark.unit
async def test_get_live_signal_empty_panel_returns_neutral():
    empty = pd.DataFrame()
    clear_cache()
    with ExitStack() as stack:
        _patch_db(stack, empty)
        s = await get_live_signal("EUR_USD")
    assert s.prob_up == 0.5
    assert s.confidence == 0.0
    assert s.score == 0.0
    assert s.components.get("reason") == "empty_panel"


@pytest.mark.unit
async def test_get_live_signal_score_to_prob_conversion():
    """prob_up = 0.5 + score/2; confidence = |score|."""
    panel = _make_panel(400)
    clear_cache()
    with ExitStack() as stack:
        _patch_db(stack, panel)
        s = await get_live_signal("EUR_USD")
    assert s.prob_up == pytest.approx(0.5 + s.score * 0.5, abs=1e-9)
    assert s.confidence == pytest.approx(abs(s.score), abs=1e-9)
    assert 0.0 <= s.prob_up <= 1.0
    assert 0.0 <= s.confidence <= 1.0


@pytest.mark.unit
def test_evict_keeps_cache_bounded():
    # Stuff the module-level cache and ensure eviction caps it
    from fx_agent.strategy.live_signal import _cache, _CACHE_MAX
    clear_cache()
    for i in range(_CACHE_MAX + 50):
        _cache[(f"PAIR{i}", str(i))] = LiveSignal(
            pair=f"PAIR{i}",
            ts=pd.Timestamp("2024-01-01", tz="UTC"),
            score=0.0, baseline_score=0.0, ai_modulation=1.0,
            prob_up=0.5, confidence=0.0,
        )
    _evict_if_needed()
    assert len(_cache) <= _CACHE_MAX
