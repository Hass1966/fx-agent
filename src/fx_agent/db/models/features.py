from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class FeatureSnapshot(Base, TimestampMixin):
    """One row per pair per timestamp containing the full feature vector.

    Stored as JSONB rather than a wide column set so the feature schema can
    evolve without a migration. The ML layer materialises a DataFrame from
    these rows at training time.
    """

    __tablename__ = "feature_snapshots"
    __table_args__ = (
        UniqueConstraint("pair", "ts", name="uq_feature_snapshot"),
        Index("ix_feature_snapshots_pair_ts", "pair", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    features: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    label_next_day_return: Mapped[float | None] = mapped_column()
    label_next_day_direction: Mapped[int | None] = mapped_column()  # -1 / 0 / +1
