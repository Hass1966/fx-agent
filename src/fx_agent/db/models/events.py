from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class MacroEvent(Base, TimestampMixin):
    """Calendar event: scheduled release with optional surprise vs forecast.

    Source can be ForexFactory, FRED-derived release calendar, central bank
    direct scrape, etc. We do not depend on any single source — the agent's
    Calendar agent unions across them.
    """

    __tablename__ = "macro_events"
    __table_args__ = (
        UniqueConstraint(
            "source", "external_id", name="uq_macro_event_source_id"
        ),
        Index("ix_macro_events_ts", "ts"),
        Index("ix_macro_events_currency_ts", "currency", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    impact: Mapped[str | None] = mapped_column(String(16))   # 'low' | 'medium' | 'high'
    forecast: Mapped[float | None] = mapped_column()
    previous: Mapped[float | None] = mapped_column()
    actual: Mapped[float | None] = mapped_column()
    surprise: Mapped[float | None] = mapped_column()         # actual - forecast, normalised
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class COTReport(Base, TimestampMixin):
    """CFTC Commitments-of-Traders weekly snapshot per currency future."""

    __tablename__ = "cot_reports"
    __table_args__ = (
        UniqueConstraint("contract", "report_date", name="uq_cot_contract_date"),
        Index("ix_cot_reports_contract_date", "contract", "report_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract: Mapped[str] = mapped_column(String(64), nullable=False)
    report_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    non_comm_long: Mapped[int | None] = mapped_column()
    non_comm_short: Mapped[int | None] = mapped_column()
    non_comm_net: Mapped[int | None] = mapped_column()
    comm_long: Mapped[int | None] = mapped_column()
    comm_short: Mapped[int | None] = mapped_column()
    open_interest: Mapped[int | None] = mapped_column()
    raw: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    source_url: Mapped[str | None] = mapped_column(Text)
