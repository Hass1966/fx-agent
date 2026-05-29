from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class PriceBar(Base, TimestampMixin):
    """OHLC candle from OANDA. Granularity is `D` for daily bars; we keep
    the column generic so we can add intraday later without a migration."""

    __tablename__ = "price_bars"
    __table_args__ = (
        UniqueConstraint("pair", "granularity", "ts", name="uq_price_bar"),
        Index("ix_price_bars_pair_ts", "pair", "ts"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    pair: Mapped[str] = mapped_column(
        ForeignKey("pairs.symbol", ondelete="CASCADE"), nullable=False
    )
    granularity: Mapped[str] = mapped_column(String(8), nullable=False)  # 'D', 'H1', 'M5'
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[float] = mapped_column(nullable=False)
    high: Mapped[float] = mapped_column(nullable=False)
    low: Mapped[float] = mapped_column(nullable=False)
    close: Mapped[float] = mapped_column(nullable=False)
    volume: Mapped[int] = mapped_column(nullable=False, default=0)
    complete: Mapped[bool] = mapped_column(nullable=False, default=True)
