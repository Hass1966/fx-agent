"""Strategy layer — pure functions that emit per-pair scores in [-1, +1].

Each `Strategy` consumes a per-pair feature panel (the same one
`ml.datasets.load_panel` produces) and returns a `pd.Series` indexed
by `ts`, where:
    +1  = strongly long the pair (buy base, sell quote)
     0  = no view
    -1  = strongly short the pair

This is the "no-AI baseline" surface. The backtester (`fx_agent.backtest`)
treats every strategy uniformly: feed the panel, get scores, simulate
P&L net of spread + swap, report metrics.

The AI overlay is added later as a wrapper strategy that consumes the
baseline score and modulates it using the ML ensemble + RAG hawkishness.
"""

from __future__ import annotations

from .ai_overlay import AIOverlayParams, AIOverlayStrategy, AIView
from .base import Strategy, clip_signal
from .carry import CarryStrategy
from .combiner import BaselineCombiner
from .live_signal import LiveSignal, clear_cache, get_live_signal
from .trend import TrendStrategy
from .value import ValueStrategy

__all__ = [
    "AIOverlayParams",
    "AIOverlayStrategy",
    "AIView",
    "BaselineCombiner",
    "CarryStrategy",
    "LiveSignal",
    "Strategy",
    "TrendStrategy",
    "ValueStrategy",
    "clear_cache",
    "clip_signal",
    "get_live_signal",
]
