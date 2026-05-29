from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class ModelArtifact(Base, TimestampMixin):
    """A trained model recorded in MLflow.

    Stays in our DB (not just MLflow) so the agentic layer can join against
    `predictions` and `calibrations` without round-tripping to MLflow.
    """

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_models_name_version"),
        Index("ix_models_name_pair_trained", "name", "pair", "trained_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)  # lightgbm | torch | ensemble
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    val_auc: Mapped[float | None] = mapped_column()
    val_logloss: Mapped[float | None] = mapped_column()
    val_brier: Mapped[float | None] = mapped_column()
    train_rows: Mapped[int | None] = mapped_column()
    feature_list: Mapped[list[str] | None] = mapped_column(JSONB)
    hyperparams: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(nullable=False, default=False)


class Prediction(Base):
    """One prediction per (pair, ts) emitted by the active model."""

    __tablename__ = "predictions"
    __table_args__ = (
        Index("ix_predictions_pair_ts", "pair", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    model_id: Mapped[int] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL")
    )
    prob_up: Mapped[float] = mapped_column(nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False)
    expected_return: Mapped[float | None] = mapped_column()
    feature_attribution: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class Calibration(Base):
    """Snapshot of calibration quality (ECE, Brier) over a holdout window."""

    __tablename__ = "calibrations"
    __table_args__ = (
        Index("ix_calibrations_model_computed", "model_name", "computed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_version: Mapped[str | None] = mapped_column(String(32))
    pair: Mapped[str | None] = mapped_column(String(16))
    ece: Mapped[float] = mapped_column(nullable=False)
    brier: Mapped[float | None] = mapped_column()
    n_samples: Mapped[int] = mapped_column(nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
