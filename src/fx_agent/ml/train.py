"""Training orchestrator — one call trains every active pair end-to-end."""

from __future__ import annotations

import time

import mlflow
import numpy as np

from ..config import REPO_ROOT
from ..constants import MAJOR_USD_PAIRS
from ..logging_setup import get_logger
from ..metrics import model_train_duration_seconds
from .calibration import expected_calibration_error
from .datasets import load_panel, make_classification_target, time_ordered_split
from .ensemble import build_meta_features, fit_ensemble
from .lightgbm_model import save_booster, train_lightgbm
from .registry import register_model, start_mlflow_run
from .torch_model import save_mlp, train_mlp

_log = get_logger(__name__)

MODEL_ROOT = REPO_ROOT / "models" / "checkpoints"


async def train_pair(pair: str) -> dict[str, float]:
    panel = await load_panel(pair)
    if panel.empty or len(panel) < 80:
        _log.warning("train.insufficient_data", pair=pair, rows=len(panel))
        return {"rows": 0.0}

    panel["target"] = make_classification_target(panel["label_next_day_direction"].fillna(0))
    splits = time_ordered_split(panel.drop(columns=["target"]), target_col="label_next_day_direction")
    y_train = (splits.y_train > 0).astype(int)
    y_val = (splits.y_val > 0).astype(int)
    y_test = (splits.y_test > 0).astype(int)

    started = time.monotonic()

    with start_mlflow_run(run_name=f"{pair}-train"):
        mlflow.log_params({"pair": pair, "rows": len(panel), "features": len(splits.feature_list)})

        # ---- LightGBM ----
        lgbm = train_lightgbm(
            splits.X_train, y_train, splits.X_val, y_val,
            num_boost_round=600, early_stopping_rounds=40,
        )
        mlflow.log_metric("lgbm_val_auc", lgbm.val_auc if not np.isnan(lgbm.val_auc) else 0.0)
        mlflow.log_metric("lgbm_val_logloss", lgbm.val_logloss)
        mlflow.log_metric("lgbm_val_brier", lgbm.val_brier)

        # ---- PyTorch MLP on meta features ----
        from .lightgbm_model import predict_proba as lgb_predict
        p_lgb_train = lgb_predict(lgbm.booster, splits.X_train[splits.feature_list])
        p_lgb_val = lgb_predict(lgbm.booster, splits.X_val[splits.feature_list])
        meta_train = build_meta_features(splits.X_train[splits.feature_list], p_lgb_train)
        meta_val = build_meta_features(splits.X_val[splits.feature_list], p_lgb_val)
        torch_res = train_mlp(
            meta_train, y_train.to_numpy(),
            meta_val, y_val.to_numpy(),
            epochs=80, batch_size=128, lr=5e-4,
        )
        mlflow.log_metric("mlp_val_auc", torch_res.val_auc if not np.isnan(torch_res.val_auc) else 0.0)
        mlflow.log_metric("mlp_val_logloss", torch_res.val_logloss)

        # ---- ensemble + calibration ----
        ens = fit_ensemble(lgbm, torch_res.model, splits.X_val, y_val, splits.feature_list)
        ens_p_val = ens.predict_proba(splits.X_val[splits.feature_list])
        ens_ece = expected_calibration_error(ens_p_val, y_val.to_numpy())
        mlflow.log_metric("ens_val_ece", ens_ece)

        # ---- persist artifacts ----
        # The local checkpoints are the source of truth (the agent reloads
        # from disk at inference time). MLflow artifact upload is best-effort;
        # it fails when the server's default-artifact-root is a docker-internal
        # path that the host client can't write to. We log the path as a tag
        # instead so MLflow remains useful for tracking.
        booster_path = MODEL_ROOT / pair / "lgbm.txt"
        mlp_path = MODEL_ROOT / pair / "mlp.pt"
        save_booster(lgbm.booster, booster_path)
        save_mlp(torch_res.model, mlp_path)
        mlflow.set_tag("local_booster_path", str(booster_path))
        mlflow.set_tag("local_mlp_path", str(mlp_path))
        for artifact_path, label in ((booster_path, "lgbm"), (mlp_path, "mlp")):
            try:
                mlflow.log_artifact(str(artifact_path), artifact_path=label)
            except Exception as e:  # noqa: BLE001
                _log.warning("mlflow.log_artifact_skipped", path=str(artifact_path), error=str(e))

        run_id = mlflow.active_run().info.run_id

    elapsed = time.monotonic() - started
    model_train_duration_seconds.labels(model="ensemble").observe(elapsed)

    await register_model(
        name=f"ensemble-{pair}",
        kind="ensemble",
        pair=pair,
        val_auc=ens.lgbm.val_auc,
        val_logloss=ens.lgbm.val_logloss,
        val_brier=ens.lgbm.val_brier,
        train_rows=len(splits.X_train),
        feature_list=splits.feature_list,
        hyperparams={"calibration": "isotonic", "mlp_in_dim": meta_train.shape[1]},
        mlflow_run_id=run_id,
        set_active=True,
    )

    _log.info("train.pair_done", pair=pair, rows=len(panel),
              lgbm_auc=lgbm.val_auc, mlp_auc=torch_res.val_auc, ens_ece=ens_ece)
    return {"rows": float(len(panel)), "lgbm_auc": lgbm.val_auc,
            "mlp_auc": torch_res.val_auc, "ens_ece": ens_ece}


async def train_all(pairs: list[str] | None = None) -> dict[str, dict[str, float]]:
    pairs = pairs or list(MAJOR_USD_PAIRS)
    out: dict[str, dict[str, float]] = {}
    for p in pairs:
        try:
            out[p] = await train_pair(p)
        except Exception as e:
            _log.error("train.pair_failed", pair=p, error=str(e))
            out[p] = {"error": 1.0}
    return out
