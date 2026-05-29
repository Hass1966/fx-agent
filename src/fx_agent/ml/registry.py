"""MLflow integration + DB model registry mirror.

We register every trained model in two places:
  1. MLflow (artifacts + params + metrics) — `fx-agent` experiment.
  2. fx-agent DB (`models` table) — so the agent can join predictions
     against the model that emitted them without round-tripping MLflow.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import mlflow
from sqlalchemy import update

from ..config import get_settings
from ..db.engine import get_session
from ..db.models import ModelArtifact
from ..logging_setup import get_logger

_log = get_logger(__name__)


@contextmanager
def start_mlflow_run(run_name: str | None = None):
    settings = get_settings()
    mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
    mlflow.set_experiment(settings.mlflow_experiment)
    with mlflow.start_run(run_name=run_name) as run:
        yield run


async def register_model(
    *,
    name: str,
    kind: str,
    pair: str,
    val_auc: float | None,
    val_logloss: float | None,
    val_brier: float | None,
    train_rows: int,
    feature_list: list[str],
    hyperparams: dict[str, Any] | None,
    mlflow_run_id: str | None,
    set_active: bool = True,
    version: str | None = None,
) -> int:
    version = version or datetime.now(tz=UTC).strftime("%Y%m%d.%H%M%S")
    async with get_session() as session:
        if set_active:
            # demote any existing active models for the same name+pair
            await session.execute(
                update(ModelArtifact)
                .where(ModelArtifact.name == name, ModelArtifact.pair == pair)
                .values(is_active=False)
            )
        m = ModelArtifact(
            name=name,
            version=version,
            kind=kind,
            pair=pair,
            trained_at=datetime.now(tz=UTC),
            val_auc=val_auc,
            val_logloss=val_logloss,
            val_brier=val_brier,
            train_rows=train_rows,
            feature_list=feature_list,
            hyperparams=hyperparams,
            mlflow_run_id=mlflow_run_id,
            is_active=set_active,
        )
        session.add(m)
        await session.flush()
        mid = m.id
        await session.commit()
    _log.info(
        "model.registered",
        name=name,
        kind=kind,
        pair=pair,
        version=version,
        mlflow_run_id=mlflow_run_id,
        model_id=mid,
    )
    return mid
