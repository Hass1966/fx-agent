from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class RiskConfig(Base, TimestampMixin):
    """Key/value risk configuration table — UI-editable.

    Values are JSONB so we can store floats, ints, lists alike. The risk
    layer reads this at the start of each tick (cheap query, indexed).
    """

    __tablename__ = "risk_config"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)


class DrawdownState(Base, TimestampMixin):
    """Singleton-style table (single row) tracking the running drawdown SM.

    Holds the current bucket: NORMAL → SOFT (monthly 5% — halve sizing) →
    HARD (10% monthly OR 2% daily — halt and require manual re-enable).
    """

    __tablename__ = "drawdown_state"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    state: Mapped[str] = mapped_column(String(16), nullable=False, default="NORMAL")
    daily_dd_pct: Mapped[float] = mapped_column(nullable=False, default=0.0)
    monthly_dd_pct: Mapped[float] = mapped_column(nullable=False, default=0.0)
    daily_start_equity_gbp: Mapped[float | None] = mapped_column()
    monthly_start_equity_gbp: Mapped[float | None] = mapped_column()
    peak_equity_gbp: Mapped[float | None] = mapped_column()
    last_reset_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KillSwitchState(Base, TimestampMixin):
    """Single row global kill switch."""

    __tablename__ = "kill_switch"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    requires_manual_reenable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class RiskEvent(Base):
    """Audit trail of every limit-breach / circuit-break / kill-switch event."""

    __tablename__ = "risk_events"
    __table_args__ = (
        Index("ix_risk_events_ts", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    pair: Mapped[str | None] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
