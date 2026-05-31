"""Live calibration tracking — Tier 1 scaffold.

Each row records a prediction once we know what actually happened the
next day. Over the 4-week walk-forward this table accumulates the
ground truth needed to:
  - measure live ECE vs train-time ECE (calibration drift)
  - per-pair hit-rate by confidence bucket (the data Q2 Tier 2 needs)
  - compare baseline_ai's prob_up against realised outcome (signal quality)

Populated by a daily Prefect / cron flow (see `health/outcome_backfill.py`).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class PredictionOutcome(Base, TimestampMixin):
    __tablename__ = "prediction_outcomes"
    __table_args__ = (
        UniqueConstraint("prediction_id", name="uq_prediction_outcomes_pid"),
        Index("ix_prediction_outcomes_pair_ts", "pair", "prediction_ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("predictions.id", ondelete="CASCADE"), nullable=False
    )
    pair: Mapped[str] = mapped_column(nullable=False)
    prediction_ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    prob_up: Mapped[float] = mapped_column(nullable=False)
    confidence: Mapped[float] = mapped_column(nullable=False)
    # The next-day realised log-return and direction sign.
    realised_return: Mapped[float] = mapped_column(nullable=False)
    realised_direction: Mapped[int] = mapped_column(nullable=False)  # -1 / +1
    # Did the prediction agree with realised?
    correct: Mapped[bool] = mapped_column(nullable=False)
    # Confidence bucket — 0.50..0.55, 0.55..0.60, ... — for ECE / hit-rate tables.
    confidence_bucket: Mapped[float] = mapped_column(nullable=False)
    resolved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
