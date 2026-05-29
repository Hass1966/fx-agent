"""LightGBM baseline classifier.

Why LightGBM as the baseline:
  - Strong out-of-the-box performance on tabular features
  - Handles missing values natively
  - Fast to train on CPU (NUC has no GPU)
  - Feature importance is interpretable for the audit log
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score

from ..logging_setup import get_logger

_log = get_logger(__name__)


@dataclass(slots=True)
class LGBMResult:
    booster: lgb.Booster
    feature_list: list[str]
    val_auc: float
    val_logloss: float
    val_brier: float
    feature_importance: dict[str, float]


DEFAULT_PARAMS: dict[str, Any] = {
    "objective": "binary",
    "metric": ["binary_logloss", "auc"],
    "learning_rate": 0.05,
    "num_leaves": 31,
    "feature_fraction": 0.9,
    "bagging_fraction": 0.9,
    "bagging_freq": 5,
    "min_data_in_leaf": 30,
    "verbose": -1,
    "seed": 42,
}


def train_lightgbm(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    *,
    num_boost_round: int = 500,
    early_stopping_rounds: int = 30,
    params: dict[str, Any] | None = None,
) -> LGBMResult:
    p = {**DEFAULT_PARAMS, **(params or {})}
    dtrain = lgb.Dataset(X_train, label=y_train)
    dval = lgb.Dataset(X_val, label=y_val, reference=dtrain)
    booster = lgb.train(
        p,
        dtrain,
        num_boost_round=num_boost_round,
        valid_sets=[dval],
        callbacks=[lgb.early_stopping(early_stopping_rounds, verbose=False), lgb.log_evaluation(0)],
    )
    proba = booster.predict(X_val, num_iteration=booster.best_iteration)
    val_auc = float(roc_auc_score(y_val, proba)) if y_val.nunique() > 1 else float("nan")
    val_ll = float(log_loss(y_val, proba, labels=[0, 1]))
    val_brier = float(brier_score_loss(y_val, proba))
    importances = dict(
        zip(
            booster.feature_name(),
            (booster.feature_importance(importance_type="gain") / 1.0).tolist(),
            strict=True,
        )
    )
    return LGBMResult(
        booster=booster,
        feature_list=list(X_train.columns),
        val_auc=val_auc,
        val_logloss=val_ll,
        val_brier=val_brier,
        feature_importance=importances,
    )


def predict_proba(booster: lgb.Booster, X: pd.DataFrame) -> np.ndarray:
    return booster.predict(X, num_iteration=getattr(booster, "best_iteration", None))


def save_booster(booster: lgb.Booster, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    booster.save_model(str(path))


def load_booster(path: Path) -> lgb.Booster:
    return lgb.Booster(model_file=str(path))
