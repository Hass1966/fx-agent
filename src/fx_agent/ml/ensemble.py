"""Stacked ensemble: LightGBM + small MLP combined linearly with calibration.

Pipeline at predict time:
  1. LightGBM produces p_lgbm.
  2. PyTorch MLP, trained on the meta-features (raw features + p_lgbm),
     produces p_mlp.
  3. Final probability = average(p_lgbm, p_mlp), then isotonic-calibrated.

Why this design: each model captures something different (trees pick up
threshold interactions; MLPs capture smooth combinations); the simple
average is robust against either being slightly miscalibrated.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .calibration import Calibrator, fit_calibration
from .lightgbm_model import LGBMResult
from .lightgbm_model import predict_proba as lgb_predict
from .torch_model import EnsembleMLP
from .torch_model import predict_proba as mlp_predict


@dataclass(slots=True)
class Ensemble:
    lgbm: LGBMResult
    mlp: EnsembleMLP
    calibrator: Calibrator
    feature_list: list[str]

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        X = X[self.feature_list]
        p_lgbm = lgb_predict(self.lgbm.booster, X)
        meta = build_meta_features(X, p_lgbm)
        p_mlp = mlp_predict(self.mlp, meta)
        avg = 0.5 * p_lgbm + 0.5 * p_mlp
        return self.calibrator.transform(avg)


def build_meta_features(X: pd.DataFrame, p_lgbm: np.ndarray) -> np.ndarray:
    """Concatenate features with LightGBM's probability.

    The MLP can't tolerate NaN/inf inputs (BCELoss errors), so we impute
    with 0.0 here. LightGBM upstream is happy with NaN natively, so this
    impute only affects the MLP / ensemble path.
    """
    mat = X.to_numpy(dtype=float)
    mat = np.nan_to_num(mat, nan=0.0, posinf=0.0, neginf=0.0)
    return np.concatenate([mat, p_lgbm.reshape(-1, 1)], axis=1)


def fit_ensemble(
    lgbm: LGBMResult,
    mlp: EnsembleMLP,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    feature_list: list[str],
) -> Ensemble:
    """Fit only the calibrator (lgbm + mlp arrive pre-trained)."""
    X_val = X_val[feature_list]
    p_lgbm = lgb_predict(lgbm.booster, X_val)
    meta = build_meta_features(X_val, p_lgbm)
    p_mlp = mlp_predict(mlp, meta)
    avg = 0.5 * p_lgbm + 0.5 * p_mlp
    cal = fit_calibration(avg, y_val.to_numpy())
    return Ensemble(lgbm=lgbm, mlp=mlp, calibrator=cal, feature_list=feature_list)
