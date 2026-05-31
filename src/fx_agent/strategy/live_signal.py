"""Live `baseline + AI overlay` signal — the production wiring.

The backtest validates that `baseline+ai` lifts aggregate Sharpe from
-0.01 to +0.19 net of spread+swap (2026-05-29). This module makes that
overlay the agent loop's live signal source.

Design:
  - One ensemble training per (pair, latest_bar_ts). The agent loop ticks
    every 60s but features advance daily, so we cache the result and only
    retrain when fresh feature data arrives.
  - Walk-forward integrity preserved: training cuts off at `last - embargo`
    so the model never trains on the bar it's predicting.
  - Score → prob_up: `prob_up = 0.5 + score * 0.5`; `confidence = |score|`.
    This keeps the rest of the agent (risk sizing, audit, etc.) unchanged.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..logging_setup import get_logger
from ..ml.datasets import load_panel
from .ai_overlay import AIOverlayParams, AIOverlayStrategy, AIView
from .base import Strategy
from .carry import CarryStrategy
from .combiner import BaselineCombiner
from .predictors import (
    _load_stance_series,
    _wf_predict,
    _wf_train_once,
)
from .trend import TrendStrategy
from .value import ValueStrategy

_log = get_logger(__name__)

# Module-level cache: (pair, latest_ts_iso) -> LiveSignal.
# Caps at _CACHE_MAX entries (FIFO eviction).
_cache: dict[tuple[str, str], "LiveSignal"] = {}
_CACHE_MAX = 64

# Per-pair asyncio.Lock so concurrent ticks on the same pair don't both
# trigger a training run on cache miss.
_locks: dict[str, asyncio.Lock] = {}


@dataclass(slots=True)
class LiveSignal:
    """Snapshot of the live signal for one pair at one timestamp."""

    pair: str
    ts: pd.Timestamp
    score: float                    # final overlay score in [-1, +1]
    baseline_score: float           # carry+trend before AI
    ai_modulation: float            # final / baseline (1.0 = no change)
    prob_up: float                  # 0..1, for risk sizing
    confidence: float               # 0..1, for the min-confidence gate
    components: dict[str, Any] = field(default_factory=dict)
    cached: bool = False


def _baseline_factory() -> Strategy:
    return BaselineCombiner([CarryStrategy(), TrendStrategy(), ValueStrategy()])


def _train_once_predict_tail(
    panel: pd.DataFrame, *, embargo_days: int, tail_bars: int
) -> tuple[pd.Series, pd.Series]:
    """Single fit on `panel[:-embargo]`, predict the trailing `tail_bars` bars.

    Returns prob_up and confidence Series aligned to the original panel
    index (NaN-free; bars without a prediction default to 0.5 / 0.0).
    """
    if "label_next_day_direction" not in panel.columns:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    work = panel.dropna(subset=["label_next_day_direction"]).copy()
    n = len(work)
    if n < 80:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    # Train cutoff respects the embargo.
    train_end = max(0, n - embargo_days)
    if train_end < 60:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    drop_cols = {"label_next_day_direction", "label_next_day_return"}
    feats = [c for c in work.columns if c not in drop_cols]

    train_block = work.iloc[:train_end]
    n_val = max(20, int(len(train_block) * 0.15))
    if len(train_block) - n_val < 40:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    X_train = train_block[feats].iloc[:-n_val]
    X_val = train_block[feats].iloc[-n_val:]
    y_train = (train_block["label_next_day_direction"].iloc[:-n_val] > 0).astype(int)
    y_val = (train_block["label_next_day_direction"].iloc[-n_val:] > 0).astype(int)

    if y_train.nunique() < 2 or y_val.nunique() < 2:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    try:
        booster, mlp, cal, fl = _wf_train_once(X_train, y_train, X_val, y_val)
    except Exception as e:  # pragma: no cover - defensive
        _log.warning("live_signal.train_failed", error=str(e))
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    # Predict the tail (includes bars in the embargo gap + the prediction bar).
    pred_start = max(train_end, n - tail_bars)
    X_pred = work[fl].iloc[pred_start:]
    if X_pred.empty:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)
    try:
        p = _wf_predict(booster, mlp, cal, fl, X_pred)
    except Exception as e:  # pragma: no cover - defensive
        _log.warning("live_signal.predict_failed", error=str(e))
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    prob = pd.Series(0.5, index=work.index)
    conf = pd.Series(0.0, index=work.index)
    prob.iloc[pred_start:] = np.clip(p, 0.0, 1.0)
    conf.iloc[pred_start:] = np.clip(np.abs(p - 0.5) * 2.0, 0.0, 1.0)
    return (
        prob.reindex(panel.index).fillna(0.5),
        conf.reindex(panel.index).fillna(0.0),
    )


async def build_live_ai_view(
    pair: str,
    panel: pd.DataFrame,
    *,
    embargo_days: int = 5,
    tail_bars: int = 30,
) -> AIView:
    """Build an `AIView` whose prob_up/confidence are populated for the
    most recent bars via a single ensemble fit on `panel[:-embargo]`.

    Stance loaded concurrently with the training run.
    """
    base_ccy = PAIR_BASE_CCY[pair]
    quote_ccy = PAIR_QUOTE_CCY[pair]
    stance_b_task = asyncio.create_task(_load_stance_series(base_ccy, panel))
    stance_q_task = asyncio.create_task(_load_stance_series(quote_ccy, panel))

    prob, conf = await asyncio.to_thread(
        _train_once_predict_tail,
        panel,
        embargo_days=embargo_days,
        tail_bars=tail_bars,
    )
    stance_b = await stance_b_task
    stance_q = await stance_q_task

    return AIView(
        pair=pair,
        prob_up=prob,
        confidence=conf,
        stance_base=stance_b,
        stance_quote=stance_q,
    )


def _evict_if_needed() -> None:
    if len(_cache) <= _CACHE_MAX:
        return
    # FIFO: drop oldest half
    n_drop = len(_cache) - (_CACHE_MAX // 2)
    for k in list(_cache.keys())[:n_drop]:
        _cache.pop(k, None)


def _lock_for(pair: str) -> asyncio.Lock:
    lk = _locks.get(pair)
    if lk is None:
        lk = asyncio.Lock()
        _locks[pair] = lk
    return lk


def clear_cache() -> None:
    """Mostly for tests — wipe the in-memory cache."""
    _cache.clear()
    _locks.clear()


async def get_live_signal(
    pair: str,
    *,
    overlay_params: AIOverlayParams | None = None,
    use_cache: bool = True,
    embargo_days: int = 5,
) -> LiveSignal:
    """Compute `baseline + AI overlay` for `pair` at the most recent bar.

    Cache key is `(pair, latest_panel_ts.isoformat())`. The cache survives
    repeated agent-loop ticks (no recompute) but invalidates as soon as
    fresh feature data lands (latest_panel_ts advances).
    """
    panel = await load_panel(pair)
    if panel.empty:
        return LiveSignal(
            pair=pair,
            ts=pd.Timestamp.now(tz="UTC"),
            score=0.0, baseline_score=0.0, ai_modulation=1.0,
            prob_up=0.5, confidence=0.0,
            components={"reason": "empty_panel"},
        )

    latest_ts = panel.index[-1]
    cache_key = (pair, latest_ts.isoformat())

    if use_cache and cache_key in _cache:
        cached = _cache[cache_key]
        # return a shallow copy with cached=True so callers can audit it
        return LiveSignal(
            pair=cached.pair, ts=cached.ts,
            score=cached.score, baseline_score=cached.baseline_score,
            ai_modulation=cached.ai_modulation,
            prob_up=cached.prob_up, confidence=cached.confidence,
            components=dict(cached.components), cached=True,
        )

    async with _lock_for(pair):
        # Re-check after acquiring the lock — another tick may have just
        # populated this entry.
        if use_cache and cache_key in _cache:
            cached = _cache[cache_key]
            return LiveSignal(
                pair=cached.pair, ts=cached.ts,
                score=cached.score, baseline_score=cached.baseline_score,
                ai_modulation=cached.ai_modulation,
                prob_up=cached.prob_up, confidence=cached.confidence,
                components=dict(cached.components), cached=True,
            )

        baseline = _baseline_factory()
        carry_sig = CarryStrategy()(panel)
        trend_sig = TrendStrategy()(panel)
        base_series = baseline(panel)
        baseline_score = float(base_series.iloc[-1])

        ai_view = await build_live_ai_view(pair, panel, embargo_days=embargo_days)
        overlay = AIOverlayStrategy(baseline=baseline, ai=ai_view, params=overlay_params)
        score = float(overlay(panel).iloc[-1])

        prob_up = float(np.clip(0.5 + score * 0.5, 0.0, 1.0))
        confidence = float(np.clip(abs(score), 0.0, 1.0))

        if abs(baseline_score) > 1e-9:
            ai_modulation = score / baseline_score
        else:
            # Baseline was neutral; report any AI-induced score relative to
            # zero by surfacing the absolute score itself.
            ai_modulation = 1.0

        components: dict[str, Any] = {
            "carry": float(carry_sig.iloc[-1]),
            "trend": float(trend_sig.iloc[-1]),
            "baseline": baseline_score,
            "ai_prob_up": float(ai_view.prob_up.iloc[-1]),
            "ai_confidence": float(ai_view.confidence.iloc[-1]),
            "stance_base": float(ai_view.stance_base.iloc[-1]),
            "stance_quote": float(ai_view.stance_quote.iloc[-1]),
            "stance_diff": float(ai_view.stance_diff.iloc[-1]),
            "final_score": score,
            "embargo_days": embargo_days,
        }

        sig = LiveSignal(
            pair=pair, ts=latest_ts,
            score=score, baseline_score=baseline_score,
            ai_modulation=ai_modulation,
            prob_up=prob_up, confidence=confidence,
            components=components, cached=False,
        )
        _cache[cache_key] = sig
        _evict_if_needed()
        return sig
