"""Predictors that build `AIView` caches for the overlay.

Two flavours:

1. `build_static_ai_view` — uses the currently-active disk-saved
   ensemble for the pair. **Suffers in-sample bias** (the ensemble was
   trained on the same panel we're now scoring). Kept for sanity
   checking the overlay's *gate logic*; do NOT report its backtest
   numbers as honest AI lift.

2. `build_walkforward_ai_view` — refits the ensemble on a rolling
   `train_min_bars` window, retraining every `refit_every_bars` bars
   with an `embargo_days` gap. Predictions for each bar come from an
   ensemble that *did not see* that bar. This is the validation path.

Both return an `AIView` containing per-bar prob_up/confidence plus
the RAG stance series for the pair's base and quote currencies.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import select

from ..constants import PAIR_BASE_CCY, PAIR_QUOTE_CCY
from ..db.engine import get_session
from ..db.models import CBStatement
from ..logging_setup import get_logger
from ..ml.calibration import fit_calibration
from ..ml.ensemble import build_meta_features
from ..ml.lightgbm_model import predict_proba as lgb_predict
from ..ml.lightgbm_model import train_lightgbm
from ..ml.torch_model import predict_proba as mlp_predict
from ..ml.torch_model import train_mlp
from ..ml.predict import _load_ensemble, get_active_model
from ..rag.sentiment_features_map import CCY_TO_BANK
from .ai_overlay import AIView

_log = get_logger(__name__)


# ---------------------------------------------------------------------------
# RAG stance series — used by both static and walk-forward predictors.
# ---------------------------------------------------------------------------
async def _load_stance_series(ccy: str, panel: pd.DataFrame) -> pd.Series:
    """Most-recent CB hawkishness for `ccy` aligned to bar timestamps.

    Pulls every `cb_statements` row for the bank that governs `ccy`,
    sorts by `published_at`, then asof-merges into the panel index
    using direction='backward' — so each bar sees only statements
    published at or before it. No leakage.
    """
    bank = CCY_TO_BANK.get(ccy)
    if bank is None:
        return pd.Series(0.0, index=panel.index)

    async with get_session() as session:
        rows = (
            await session.execute(
                select(CBStatement.published_at, CBStatement.extracted)
                .where(
                    CBStatement.bank == bank,
                    CBStatement.extracted.is_not(None),
                )
                .order_by(CBStatement.published_at.asc())
            )
        ).all()

    if not rows:
        return pd.Series(0.0, index=panel.index)

    def _hawk(payload: object) -> float:
        if isinstance(payload, dict):
            v = payload.get("hawkishness")
            if v is None:
                return 0.0
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0
        return 0.0

    df = pd.DataFrame(
        {
            "ts": [pd.Timestamp(r[0]) for r in rows],
            "hawk": [_hawk(r[1]) for r in rows],
        }
    )
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.sort_values("ts").reset_index(drop=True)
    target = pd.DataFrame({"ts": panel.index}).sort_values("ts").reset_index()
    merged = pd.merge_asof(target, df, on="ts", direction="backward")
    out = pd.Series(
        merged["hawk"].fillna(0.0).to_numpy(), index=panel.index
    )
    return out


# ---------------------------------------------------------------------------
# Ensemble probability series.
# ---------------------------------------------------------------------------
def _drop_labels(panel: pd.DataFrame) -> pd.DataFrame:
    return panel.drop(
        columns=[
            c
            for c in ("label_next_day_return", "label_next_day_direction")
            if c in panel.columns
        ],
        errors="ignore",
    )


def _features_to_array(X: pd.DataFrame) -> np.ndarray:
    mat = X.to_numpy(dtype=float)
    return np.nan_to_num(mat, nan=0.0, posinf=0.0, neginf=0.0)


async def _static_prob_series(pair: str, panel: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Score every bar with the *single* trained ensemble on disk.

    Returns (prob_up, confidence). Both are zero-filled where the model
    cannot speak (e.g. missing artefact, NaN features).
    """
    artifact = await get_active_model(pair)
    if artifact is None:
        _log.warning("ai.static.no_model", pair=pair)
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    feats = artifact.feature_list or [
        c for c in panel.columns if c not in {"label_next_day_return", "label_next_day_direction"}
    ]
    feats = [f for f in feats if f in panel.columns]
    label_col = "label_next_day_direction"
    if label_col in panel.columns:
        labels = panel[label_col]
        work = _drop_labels(panel).loc[labels.notna()]
        labels = labels.loc[work.index]
    else:
        work = _drop_labels(panel)
        labels = pd.Series(0, index=work.index)
    if not feats or work.empty:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)
    panel = work  # rebind to the labelled rows

    X = panel[feats]
    # Use the most-recent window for calibrator fit (matches predict.py)
    y_recent = (
        labels.iloc[-200:-1]
        .fillna(0)
        .gt(0)
        .astype(int)
    )
    X_recent = X.iloc[-200:-1]
    if len(X_recent) < 30:
        X_recent = X.iloc[:-1]
        y_recent = labels.iloc[:-1].fillna(0).gt(0).astype(int)

    try:
        ens = _load_ensemble(pair, feats, X_recent, y_recent)
    except Exception as e:
        _log.warning("ai.static.load_failed", pair=pair, error=str(e))
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    proba = ens.predict_proba(X)
    prob_up = pd.Series(proba, index=X.index)
    confidence = (prob_up - 0.5).abs() * 2.0
    return prob_up.clip(0.0, 1.0), confidence.clip(0.0, 1.0)


# ---------------------------------------------------------------------------
# Walk-forward ensemble fit + predict (the honest path).
# ---------------------------------------------------------------------------
def _wf_train_once(
    X_train: pd.DataFrame, y_train: pd.Series, X_val: pd.DataFrame, y_val: pd.Series
):
    """Inline mini-train: LightGBM + tiny MLP + isotonic. No MLflow."""
    lgbm = train_lightgbm(
        X_train, y_train, X_val, y_val,
        num_boost_round=300, early_stopping_rounds=30,
    )
    p_lgb_train = lgb_predict(lgbm.booster, X_train)
    p_lgb_val = lgb_predict(lgbm.booster, X_val)
    meta_train = build_meta_features(X_train, p_lgb_train)
    meta_val = build_meta_features(X_val, p_lgb_val)
    torch_res = train_mlp(
        meta_train, y_train.to_numpy(),
        meta_val, y_val.to_numpy(),
        epochs=40, batch_size=128, lr=5e-4,
    )
    p_mlp_val = mlp_predict(torch_res.model, meta_val)
    avg = 0.5 * p_lgb_val + 0.5 * p_mlp_val
    cal = fit_calibration(avg, y_val.to_numpy())
    return lgbm.booster, torch_res.model, cal, list(X_train.columns)


def _wf_predict(booster, mlp, cal, feature_list, X: pd.DataFrame) -> np.ndarray:
    X = X[feature_list]
    p_lgb = lgb_predict(booster, X)
    meta = build_meta_features(X, p_lgb)
    p_mlp = mlp_predict(mlp, meta)
    avg = 0.5 * p_lgb + 0.5 * p_mlp
    return cal.transform(avg)


def _walkforward_prob_series(
    panel: pd.DataFrame,
    *,
    train_min_bars: int,
    embargo_days: int,
    refit_every_bars: int,
    val_frac: float = 0.15,
) -> tuple[pd.Series, pd.Series]:
    """Run walk-forward fit+predict over the panel.

    At each refit point t (every `refit_every_bars` bars starting from
    `train_min_bars`):
      - training window = panel[: t - embargo_days]
      - inner train/val split at `val_frac`
      - predict bars [t, t + refit_every_bars - 1] using the fitted model
    Returns prob_up + confidence aligned to panel.index. Bars before
    the first refit point get prob=0.5, conf=0 (model has no view).
    """
    if "label_next_day_direction" not in panel.columns:
        return pd.Series(0.5, index=panel.index), pd.Series(0.0, index=panel.index)

    # Drop unlabelled rows but KEEP the label column for the inner split.
    work = panel.dropna(subset=["label_next_day_direction"]).copy()
    drop_cols = {"label_next_day_direction", "label_next_day_return"}
    feats = [c for c in work.columns if c not in drop_cols]

    n = len(work)
    prob = pd.Series(0.5, index=work.index, name="prob_up")
    conf = pd.Series(0.0, index=work.index, name="confidence")

    refit_starts = list(range(train_min_bars, n, refit_every_bars))
    if not refit_starts:
        return (
            prob.reindex(panel.index).fillna(0.5),
            conf.reindex(panel.index).fillna(0.0),
        )

    for t in refit_starts:
        train_end = t - embargo_days
        if train_end < 60:  # too little to learn anything
            continue
        train_block = work.iloc[:train_end]
        if len(train_block) < 60:
            continue

        # Inner train/val split
        n_val = max(20, int(len(train_block) * val_frac))
        X_train = train_block[feats].iloc[:-n_val]
        X_val = train_block[feats].iloc[-n_val:]
        y_train_int = (train_block["label_next_day_direction"].iloc[:-n_val] > 0).astype(int)
        y_val_int = (train_block["label_next_day_direction"].iloc[-n_val:] > 0).astype(int)
        if y_train_int.nunique() < 2 or y_val_int.nunique() < 2:
            continue  # degenerate label distribution

        try:
            booster, mlp, cal, fl = _wf_train_once(X_train, y_train_int, X_val, y_val_int)
        except Exception as e:
            _log.warning("ai.walkforward.train_failed", t=t, error=str(e))
            continue

        # Predict the next refit_every_bars bars
        block_end = min(n, t + refit_every_bars)
        X_pred = work[fl].iloc[t:block_end]
        if X_pred.empty:
            continue
        try:
            p = _wf_predict(booster, mlp, cal, fl, X_pred)
        except Exception as e:
            _log.warning("ai.walkforward.predict_failed", t=t, error=str(e))
            continue
        prob.iloc[t:block_end] = np.clip(p, 0.0, 1.0)
        conf.iloc[t:block_end] = np.clip(np.abs(p - 0.5) * 2.0, 0.0, 1.0)

    return (
        prob.reindex(panel.index).fillna(0.5),
        conf.reindex(panel.index).fillna(0.0),
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
async def build_static_ai_view(pair: str, panel: pd.DataFrame) -> AIView:
    """Static (in-sample) ensemble + RAG stance. Sanity-check only."""
    prob, conf = await _static_prob_series(pair, panel)
    base_ccy = PAIR_BASE_CCY[pair]
    quote_ccy = PAIR_QUOTE_CCY[pair]
    stance_b = await _load_stance_series(base_ccy, panel)
    stance_q = await _load_stance_series(quote_ccy, panel)
    return AIView(
        pair=pair,
        prob_up=prob.reindex(panel.index).fillna(0.5),
        confidence=conf.reindex(panel.index).fillna(0.0),
        stance_base=stance_b,
        stance_quote=stance_q,
    )


async def build_walkforward_ai_view(
    pair: str,
    panel: pd.DataFrame,
    *,
    train_min_bars: int = 252,
    embargo_days: int = 5,
    refit_every_bars: int = 21,
) -> AIView:
    """Walk-forward retrained ensemble + RAG stance. Honest evaluation path.

    Note: this runs LightGBM+MLP training inside a CPU-bound loop. For 7
    pairs × ~12 refits × ~1.5s each, expect ~2 minutes total. Offloaded
    via `asyncio.to_thread` so the event loop stays responsive (RAG
    stance loads concurrently).
    """
    # Concurrent stance loads — these are cheap DB queries.
    base_ccy = PAIR_BASE_CCY[pair]
    quote_ccy = PAIR_QUOTE_CCY[pair]
    stance_b_task = asyncio.create_task(_load_stance_series(base_ccy, panel))
    stance_q_task = asyncio.create_task(_load_stance_series(quote_ccy, panel))

    prob, conf = await asyncio.to_thread(
        _walkforward_prob_series,
        panel,
        train_min_bars=train_min_bars,
        embargo_days=embargo_days,
        refit_every_bars=refit_every_bars,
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
