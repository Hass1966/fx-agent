from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from fx_agent.strategy import (
    AIOverlayParams,
    AIOverlayStrategy,
    AIView,
)
from fx_agent.strategy.base import Strategy


class _ConstSignal(Strategy):
    """Returns the same score on every bar — useful for isolating the overlay's effect."""

    def __init__(self, name: str, value: float) -> None:
        self.name = name
        self.value = value

    def score(self, panel: pd.DataFrame) -> pd.Series:
        return pd.Series(self.value, index=panel.index)


@pytest.fixture
def panel() -> pd.DataFrame:
    n = 200
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    return pd.DataFrame({"close": np.linspace(1.0, 1.1, n)}, index=idx)


def _view(
    idx: pd.DatetimeIndex,
    prob_up: float,
    stance_base: float = 0.0,
    stance_quote: float = 0.0,
) -> AIView:
    return AIView(
        pair="EUR_USD",
        prob_up=pd.Series(prob_up, index=idx),
        confidence=pd.Series(abs(prob_up - 0.5) * 2.0, index=idx),
        stance_base=pd.Series(stance_base, index=idx),
        stance_quote=pd.Series(stance_quote, index=idx),
    )


@pytest.mark.unit
def test_ai_view_derives_dir_and_stance(panel: pd.DataFrame):
    v = _view(panel.index, prob_up=0.7, stance_base=0.5, stance_quote=-0.2)
    assert v.ai_dir.iloc[0] == pytest.approx(0.4)
    assert v.stance_diff.iloc[0] == pytest.approx(0.7)


@pytest.mark.unit
def test_neutral_ai_passes_baseline_through(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.4)
    v = _view(panel.index, prob_up=0.5)  # zero confidence → AI silent
    overlay = AIOverlayStrategy(base, v)
    out = overlay(panel)
    assert np.allclose(out.values, 0.4, atol=1e-12)


@pytest.mark.unit
def test_agreement_amplifies_long(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.4)
    v = _view(panel.index, prob_up=0.9)  # strong long with conf 0.8
    overlay = AIOverlayStrategy(base, v, AIOverlayParams(amp=0.5, stance_weight=0.0))
    out = overlay(panel)
    # multiplier should be 1 + 1*0.8*0.5 = 1.4, so 0.4*1.4 = 0.56
    assert out.iloc[-1] == pytest.approx(0.56, abs=1e-9)


@pytest.mark.unit
def test_disagreement_dampens(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.4)
    v = _view(panel.index, prob_up=0.1)  # strong short with conf 0.8
    overlay = AIOverlayStrategy(base, v, AIOverlayParams(amp=0.5, stance_weight=0.0))
    out = overlay(panel)
    # multiplier = 1 + (-1)*0.8*0.5 = 0.6, so 0.4*0.6 = 0.24
    assert out.iloc[-1] == pytest.approx(0.24, abs=1e-9)


@pytest.mark.unit
def test_block_on_strong_disagreement(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.4)
    v = _view(panel.index, prob_up=0.05)  # very strong short with conf 0.9
    overlay = AIOverlayStrategy(
        base, v, AIOverlayParams(amp=0.5, block_on_strong_disagree=0.6),
    )
    out = overlay(panel)
    assert out.iloc[-1] == pytest.approx(0.0, abs=1e-9)


@pytest.mark.unit
def test_low_confidence_below_threshold_passes_through(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.5)
    # prob_up=0.52 → conf=0.04, well below default 0.10
    v = _view(panel.index, prob_up=0.52)
    overlay = AIOverlayStrategy(base, v)
    out = overlay(panel)
    assert np.allclose(out.values, 0.5, atol=1e-12)


@pytest.mark.unit
def test_stance_nudge_bounded_by_baseline(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.4)
    # Strong stance differential, but baseline magnitude limits the nudge.
    v = _view(panel.index, prob_up=0.5, stance_base=1.0, stance_quote=-1.0)
    overlay = AIOverlayStrategy(
        base, v, AIOverlayParams(amp=0.0, stance_weight=0.1),
    )
    out = overlay(panel)
    # AI silent on direction → mult=1; nudge = stance_diff * w * |baseline|
    #                                       = 2.0 * 0.1 * 0.4 = 0.08
    assert out.iloc[-1] == pytest.approx(0.48, abs=1e-9)


@pytest.mark.unit
def test_overlay_cannot_create_signal_when_baseline_zero(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.0)
    v = _view(panel.index, prob_up=0.95, stance_base=1.0, stance_quote=-1.0)
    overlay = AIOverlayStrategy(base, v)
    out = overlay(panel)
    # Multiplicative: 0 * anything = 0. And nudge scales by |base|=0 too.
    assert (out == 0.0).all()


@pytest.mark.unit
def test_overlay_clipped_to_unit_interval(panel: pd.DataFrame):
    base = _ConstSignal("base", 0.9)
    v = _view(panel.index, prob_up=0.99)  # conf ≈ 0.98
    overlay = AIOverlayStrategy(
        base, v, AIOverlayParams(amp=1.0),  # extreme amp
    )
    out = overlay(panel)
    # Multiplier could go to ~1.98; 0.9 * 1.98 = 1.78, must clip to 1.0
    assert out.between(-1.0, 1.0).all()
    assert out.iloc[-1] == pytest.approx(1.0, abs=1e-9)


@pytest.mark.unit
def test_overlay_preserves_sign_for_agreement(panel: pd.DataFrame):
    # When AI agrees, the sign of overlay matches baseline's sign.
    for base_val in (-0.3, 0.3, -0.7, 0.7):
        base = _ConstSignal("base", base_val)
        v = _view(panel.index, prob_up=0.7 if base_val > 0 else 0.3)
        overlay = AIOverlayStrategy(base, v)
        out = overlay(panel)
        assert (np.sign(out.iloc[-1]) == np.sign(base_val))
