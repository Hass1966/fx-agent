"""Inference: reload active model for a pair and produce a probability."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sqlalchemy import select

from ..config import REPO_ROOT
from ..db.engine import get_session
from ..db.models import ModelArtifact
from ..exceptions import ModelNotFound
from ..logging_setup import get_logger
from .calibration import Calibrator, fit_calibration
from .datasets import load_panel
from .ensemble import Ensemble, build_meta_features
from .lightgbm_model import LGBMResult, load_booster
from .lightgbm_model import predict_proba as lgb_predict
from .torch_model import load_mlp
from .torch_model import predict_proba as mlp_predict

_log = get_logger(__name__)
MODEL_ROOT = REPO_ROOT / "models" / "checkpoints"


@dataclass(slots=True)
class PredictionResult:
    pair: str
    ts: pd.Timestamp
    prob_up: float
    confidence: float
    feature_attribution: dict[str, float]
    model_id: int | None
    feature_list: list[str]


async def get_active_model(pair: str) -> ModelArtifact | None:
    async with get_session() as session:
        return await session.scalar(
            select(ModelArtifact)
            .where(
                ModelArtifact.pair == pair,
                ModelArtifact.is_active.is_(True),
                ModelArtifact.kind == "ensemble",
            )
            .order_by(ModelArtifact.trained_at.desc())
            .limit(1)
        )


def _load_ensemble(pair: str, feature_list: list[str], X_val: pd.DataFrame, y_val: pd.Series) -> Ensemble:
    booster = load_booster(MODEL_ROOT / pair / "lgbm.txt")
    p_lgb_val = lgb_predict(booster, X_val[feature_list])
    meta_val = build_meta_features(X_val[feature_list], p_lgb_val)
    mlp = load_mlp(MODEL_ROOT / pair / "mlp.pt", in_dim=meta_val.shape[1])
    p_mlp_val = mlp_predict(mlp, meta_val)
    avg = 0.5 * p_lgb_val + 0.5 * p_mlp_val
    cal: Calibrator = fit_calibration(avg, y_val.to_numpy())
    lgbm_res = LGBMResult(
        booster=booster, feature_list=feature_list,
        val_auc=float("nan"), val_logloss=float("nan"), val_brier=float("nan"),
        feature_importance={},
    )
    return Ensemble(lgbm=lgbm_res, mlp=mlp, calibrator=cal, feature_list=feature_list)


async def predict_latest(pair: str) -> PredictionResult:
    artifact = await get_active_model(pair)
    if artifact is None:
        raise ModelNotFound(f"no active ensemble for {pair}")
    panel = await load_panel(pair)
    if panel.empty:
        raise ModelNotFound(f"no features for {pair}")
    feats = artifact.feature_list or [c for c in panel.columns
                                      if c not in {"label_next_day_return", "label_next_day_direction"}]
    panel = panel.dropna(subset=["label_next_day_direction"])
    # use the *latest* row as the inference target
    X_latest = panel[feats].iloc[[-1]]
    # use the second-most-recent slice for re-fit calibration (cheap and stable)
    y_recent = (panel["label_next_day_direction"].iloc[-200:-1] > 0).astype(int)
    X_recent = panel[feats].iloc[-200:-1]
    if len(X_recent) < 30:
        X_recent = panel[feats].iloc[:-1]
        y_recent = (panel["label_next_day_direction"].iloc[:-1] > 0).astype(int)

    ens = _load_ensemble(pair, feats, X_recent, y_recent)
    proba = float(ens.predict_proba(X_latest)[0])
    confidence = abs(proba - 0.5) * 2.0  # 0=neutral, 1=certain

    # crude feature attribution: |z-score of latest row| * |feature importance|
    booster = ens.lgbm.booster
    importance = dict(
        zip(
            booster.feature_name(),
            booster.feature_importance(importance_type="gain").tolist(),
            strict=True,
        )
    )
    means = X_recent.mean()
    stds = X_recent.std().replace(0, np.nan)
    z = (X_latest.iloc[0] - means) / stds

    def _safe(v: float) -> float:
        # JSONB rejects NaN/inf — coerce any non-finite to 0.
        if v is None or not np.isfinite(v):
            return 0.0
        return float(v)

    attribution = {
        f: _safe(abs(_safe(z.get(f, 0.0))) * importance.get(f, 0.0))
        for f in feats
    }
    top = dict(sorted(attribution.items(), key=lambda kv: -kv[1])[:10])

    return PredictionResult(
        pair=pair,
        ts=panel.index[-1],
        prob_up=proba,
        confidence=confidence,
        feature_attribution=top,
        model_id=artifact.id,
        feature_list=feats,
    )
