"""AI overlay — wraps a baseline strategy and modulates it via:

  1. **Ensemble forecast** (LightGBM + MLP + isotonic) — smooth agreement gate.
     If AI agrees with baseline, amplify by up to `amp` × confidence.
     If AI disagrees, dampen down to `1 - amp` × confidence.
  2. **RAG hawkishness** — small additive nudge: when base-ccy CB is
     hawkish vs quote, lean long; vice versa. Bounded.

The overlay is multiplicative: if baseline says 0 (no trade), AI cannot
*open* a trade. AI's job is to time/size/gate, never to predict raw
direction in isolation. This is the explicit FX-edges architecture
decision from the 2026-05-29 handoff.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .base import Strategy, clip_signal


@dataclass(slots=True)
class AIView:
    """Pre-computed per-bar AI inputs for a single pair.

    Each Series is indexed by the same `panel.index` used at score time.
    """

    pair: str
    prob_up: pd.Series       # ensemble probability, 0..1; 0.5 = no view
    confidence: pd.Series    # |prob_up - 0.5| * 2, 0..1
    stance_base: pd.Series   # hawkishness of base-ccy CB, -1..+1
    stance_quote: pd.Series  # hawkishness of quote-ccy CB, -1..+1

    @property
    def stance_diff(self) -> pd.Series:
        """base_hawk − quote_hawk ∈ [-2, +2]. Positive → lean long pair."""
        return (self.stance_base - self.stance_quote).fillna(0.0)

    @property
    def ai_dir(self) -> pd.Series:
        """Direction in [-1, +1]: 2*(prob_up - 0.5)."""
        return (2.0 * (self.prob_up - 0.5)).fillna(0.0).clip(-1, 1)


@dataclass(slots=True)
class AIOverlayParams:
    amp: float = 0.5            # agreement amplification factor (1 ± amp*conf)
    stance_weight: float = 0.05  # additive nudge per unit stance_diff
    min_confidence: float = 0.10  # below this, AI doesn't speak (pass-through)
    block_on_strong_disagree: float = 0.0  # if >0, full block on disagree+high conf


class AIOverlayStrategy(Strategy):
    """Multiplicative overlay over a baseline strategy.

    score = clip( baseline * mult + nudge ),

    where:
      mult  = 1.0 + agreement * conf * amp   (∈ [1-amp, 1+amp])
      nudge = stance_diff * stance_weight * |baseline|

    The nudge is bounded by |baseline| so we never *create* a trade where
    baseline was zero. That preserves the "AI as timer/sizer, not director"
    contract.
    """

    name = "baseline+ai"

    def __init__(
        self,
        baseline: Strategy,
        ai: AIView,
        params: AIOverlayParams | None = None,
    ) -> None:
        self.baseline = baseline
        self.ai = ai
        self.params = params or AIOverlayParams()

    def score(self, panel: pd.DataFrame) -> pd.Series:
        p = self.params
        base = self.baseline(panel).astype(float)

        idx = panel.index
        prob = self.ai.prob_up.reindex(idx).ffill().fillna(0.5)
        conf = self.ai.confidence.reindex(idx).ffill().fillna(0.0).clip(0.0, 1.0)
        ai_dir = (2.0 * (prob - 0.5)).clip(-1.0, 1.0)
        stance = self.ai.stance_diff.reindex(idx).ffill().fillna(0.0)

        # ENSEMBLE GATE — direction modulator is silent below min confidence.
        speak = (conf >= p.min_confidence).astype(float)
        agreement = np.sign(base) * np.sign(ai_dir)
        mult = 1.0 + agreement * conf * p.amp * speak

        # Optional full-block on strong disagreement.
        if p.block_on_strong_disagree > 0:
            block_mask = (agreement < 0) & (conf >= p.block_on_strong_disagree)
            mult = mult.where(~block_mask, 0.0)

        # RAG STANCE NUDGE — independent of ensemble confidence.
        # Stance is published once per CB meeting; it's perfectly valid for
        # it to lean a baseline trade in/out even when the ML side has no
        # view. Always bounded by |baseline| so it can't manufacture a
        # signal where baseline is zero.
        nudge = stance * p.stance_weight * base.abs()
        return clip_signal(base * mult + nudge)
