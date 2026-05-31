"""Combiner — blends multiple strategies into one signal.

`BaselineCombiner` is the **benchmark** the AI overlay must beat. It's
intentionally simple: equal-weight blend of carry + trend (value=0), then
clip. No look-ahead, no fitted weights — that way the lift attributed to
AI is unambiguous.

When you add a risk-parity (inverse-vol) variant later, inherit and
override `_weights` so the baseline remains identical for comparison.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .base import Strategy, clip_signal


@dataclass(slots=True)
class CombinerParams:
    weights: dict[str, float] = field(
        default_factory=lambda: {"carry": 0.5, "trend": 0.5}
    )


class BaselineCombiner(Strategy):
    """Risk-equal-weighted combiner. Default = 0.5 carry + 0.5 trend."""

    name = "baseline"

    def __init__(
        self,
        strategies: list[Strategy],
        params: CombinerParams | None = None,
    ) -> None:
        if not strategies:
            raise ValueError("BaselineCombiner needs at least one sub-strategy")
        self.strategies = strategies
        self.params = params or CombinerParams()

    def _weights(self) -> dict[str, float]:
        """Resolve weights for the strategies actually present."""
        avail = {s.name for s in self.strategies}
        w = {k: v for k, v in self.params.weights.items() if k in avail}
        # default any uncovered names to 0
        for s in self.strategies:
            w.setdefault(s.name, 0.0)
        total = sum(abs(v) for v in w.values()) or 1.0
        return {k: v / total for k, v in w.items()}

    def score(self, panel: pd.DataFrame) -> pd.Series:
        w = self._weights()
        out: pd.Series | None = None
        for s in self.strategies:
            contrib = s(panel) * w[s.name]
            out = contrib if out is None else out.add(contrib, fill_value=0.0)
        assert out is not None
        return clip_signal(out).rename(self.name)
