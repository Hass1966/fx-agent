from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class Order(Base, TimestampMixin):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_pair_ts", "pair", "submitted_at"),
        Index("ix_orders_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    decision_id: Mapped[int | None] = mapped_column(
        ForeignKey("decisions.id", ondelete="SET NULL")
    )
    broker_order_id: Mapped[str | None] = mapped_column(String(64))
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    units: Mapped[int] = mapped_column(nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False, default="MARKET")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    stop_loss: Mapped[float | None] = mapped_column()
    take_profit: Mapped[float | None] = mapped_column()
    reject_reason: Mapped[str | None] = mapped_column(Text)


class Fill(Base):
    __tablename__ = "fills"
    __table_args__ = (
        Index("ix_fills_order", "order_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    broker_fill_id: Mapped[str | None] = mapped_column(String(64))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    units: Mapped[int] = mapped_column(nullable=False)
    price: Mapped[float] = mapped_column(nullable=False)
    commission_gbp: Mapped[float] = mapped_column(nullable=False, default=0.0)
    financing_gbp: Mapped[float] = mapped_column(nullable=False, default=0.0)


class Position(Base, TimestampMixin):
    __tablename__ = "positions"
    __table_args__ = (
        Index("ix_positions_pair_status", "pair", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    side: Mapped[str] = mapped_column(String(8), nullable=False)
    units: Mapped[int] = mapped_column(nullable=False)
    entry_price: Mapped[float] = mapped_column(nullable=False)
    stop_loss: Mapped[float | None] = mapped_column()
    take_profit: Mapped[float | None] = mapped_column()
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_price: Mapped[float | None] = mapped_column()
    status: Mapped[str] = mapped_column(String(8), nullable=False, default="OPEN")
    realised_gbp: Mapped[float | None] = mapped_column()
    unrealised_gbp: Mapped[float | None] = mapped_column()
    opening_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL")
    )
    closing_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL")
    )


class EquityPoint(Base):
    """Point-in-time equity snapshot — feeds the equity curve dashboard."""

    __tablename__ = "equity_curve"
    __table_args__ = (
        Index("ix_equity_curve_ts", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    equity_gbp: Mapped[float] = mapped_column(nullable=False)
    cash_gbp: Mapped[float] = mapped_column(nullable=False)
    open_pnl_gbp: Mapped[float] = mapped_column(nullable=False, default=0.0)
    realised_pnl_today_gbp: Mapped[float] = mapped_column(nullable=False, default=0.0)
    drawdown_pct: Mapped[float] = mapped_column(nullable=False, default=0.0)
    peak_equity_gbp: Mapped[float | None] = mapped_column()
