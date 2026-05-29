from __future__ import annotations

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, TimestampMixin


class Pair(Base, TimestampMixin):
    """A tradable currency pair.

    Pairs are seeded from `constants.MAJOR_USD_PAIRS`. The UI can add more
    via the /pairs endpoint, which is why this is a DB row rather than a
    constant.
    """

    __tablename__ = "pairs"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)   # e.g. "EUR_USD"
    base_ccy: Mapped[str] = mapped_column(String(3), nullable=False)
    quote_ccy: Mapped[str] = mapped_column(String(3), nullable=False)
    pip_size: Mapped[float] = mapped_column(nullable=False, default=0.0001)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    display_name: Mapped[str | None] = mapped_column(String(64))
