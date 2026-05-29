"""GBP P&L computation.

The single piece of arithmetic that has bitten almost every cross-currency
trading system. Everything routes through `fx_conversion.py`.
"""

from __future__ import annotations

from sqlalchemy import select

from ..constants import PAIR_QUOTE_CCY, PositionStatus
from ..data.fx_conversion import FXConverter
from ..db.engine import get_session
from ..db.models import Position


async def compute_position_pnl_gbp(
    *, position: Position, current_price: float, fx: FXConverter
) -> float:
    """Unrealised P&L for one open position in GBP."""
    if position.side == "LONG":
        pnl_quote = (current_price - position.entry_price) * position.units
    else:
        pnl_quote = (position.entry_price - current_price) * position.units
    quote_ccy = PAIR_QUOTE_CCY[position.pair]
    return await fx.to_gbp(pnl_quote, quote_ccy)


async def compute_open_pnl_gbp(
    pricing: dict[str, dict[str, float]],
    fx: FXConverter,
) -> tuple[float, dict[int, float]]:
    """Sum P&L over all open positions; also return per-position breakdown."""
    async with get_session() as session:
        rows = (
            await session.execute(
                select(Position).where(Position.status == PositionStatus.OPEN.value)
            )
        ).scalars().all()
    total = 0.0
    per: dict[int, float] = {}
    for pos in rows:
        price = pricing.get(pos.pair, {}).get("mid")
        if price is None:
            continue
        pnl = await compute_position_pnl_gbp(position=pos, current_price=price, fx=fx)
        per[pos.id] = pnl
        total += pnl
    return total, per
