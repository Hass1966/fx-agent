"""Strategy ABC and shared helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
import pandas as pd


def clip_signal(s: pd.Series) -> pd.Series:
    """Force every value into [-1, +1] and treat NaN/inf as "no view".

    Order matters: we replace ±inf with 0 *before* clipping, so a
    divergent value (inf) becomes "no view" (0) rather than the maximum
    conviction (±1). NaN likewise.

    This is the contract every strategy returns through; the backtester
    relies on it (sizing uses |score| as the position fraction).
    """
    return (
        s.replace([np.inf, -np.inf], 0.0)
        .fillna(0.0)
        .clip(lower=-1.0, upper=1.0)
    )


@dataclass(slots=True)
class StrategyParams:
    """Common knobs. Subclass for strategy-specific params."""

    pair: str


class Strategy(ABC):
    """Pure, stateless mapping from feature panel to signal series.

    Every strategy implements one method: `score(panel)`. The panel is
    a per-pair DataFrame whose index is the bar timestamp. The output is
    a Series of the same length, values in [-1, +1].

    The base implementation never calls the DB and never reads the
    `label_*` columns — that would be lookahead. Subclasses must not
    either.
    """

    name: str = "abstract"

    @abstractmethod
    def score(self, panel: pd.DataFrame) -> pd.Series:
        ...

    def __call__(self, panel: pd.DataFrame) -> pd.Series:
        s = self.score(panel)
        return clip_signal(s).rename(self.name)


def _safe_div(a: pd.Series, b: pd.Series) -> pd.Series:
    """Element-wise a/b, with 0 where b is 0 or NaN."""
    return (a / b.replace(0, np.nan)).replace([np.inf, -np.inf], 0.0).fillna(0.0)


def smooth_threshold(x: pd.Series, low: float, high: float) -> pd.Series:
    """Smooth ramp: 0 below `low`, 1 above `high`, linear in between.

    Used to "gate" signals — e.g. carry only kicks in when |z| > 0.5
    rather than flipping abruptly at 0.
    """
    if high <= low:
        raise ValueError("high must exceed low")
    return ((x - low) / (high - low)).clip(lower=0.0, upper=1.0)
