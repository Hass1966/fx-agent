"""Order builder + submitter.

Persists `orders`, `fills`, and `positions` rows in the same transaction
that calls OANDA. The agent never short-circuits this — every executed
trade flows through `submit_order()`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select

from ..constants import OrderStatus, PositionStatus, Side
from ..db.engine import get_session
from ..db.models import Fill, Order, Position
from ..exceptions import BrokerRejected
from ..logging_setup import get_logger
from ..metrics import trades_total
from .broker import Broker

_log = get_logger(__name__)


@dataclass(slots=True)
class OrderRequest:
    pair: str
    side: Side
    units: int               # signed; >0 long, <0 short
    stop_loss_price: float
    take_profit_price: float | None
    decision_id: int | None = None
    session_label: str = "UNKNOWN"


async def submit_order(req: OrderRequest, *, broker: Broker) -> Order:
    if req.units == 0:
        raise ValueError("OrderRequest.units must be non-zero")
    client_id = f"fxagent-{uuid.uuid4().hex[:16]}"
    now = datetime.now(tz=UTC)
    async with get_session() as session:
        order = Order(
            pair=req.pair,
            decision_id=req.decision_id,
            side=req.side.value,
            units=abs(req.units),
            order_type="MARKET",
            submitted_at=now,
            status=OrderStatus.PENDING.value,
            stop_loss=req.stop_loss_price,
            take_profit=req.take_profit_price,
        )
        session.add(order)
        await session.flush()

        try:
            broker_resp = await broker.submit_market(
                pair=req.pair,
                units=req.units,
                stop_loss_price=req.stop_loss_price,
                take_profit_price=req.take_profit_price,
                client_extensions_id=client_id,
            )
        except BrokerRejected as e:
            order.status = OrderStatus.REJECTED.value
            order.reject_reason = str(e)
            await session.commit()
            _log.warning("execution.order.rejected", pair=req.pair, error=str(e))
            raise

        order_fill = broker_resp.get("orderFillTransaction") or {}
        if not order_fill:
            order.status = OrderStatus.REJECTED.value
            order.reject_reason = "no fill returned by broker"
            await session.commit()
            raise BrokerRejected("no fill returned")
        order.broker_order_id = order_fill.get("orderID") or order_fill.get("id")
        order.status = OrderStatus.FILLED.value

        fill_price = float(order_fill.get("price", 0.0))
        fill_units_raw = order_fill.get("units", "0")
        fill_units = abs(int(float(fill_units_raw)))
        commission_gbp = float(order_fill.get("commission", 0.0))
        financing_gbp = float(order_fill.get("financing", 0.0))

        fill = Fill(
            order_id=order.id,
            broker_fill_id=order_fill.get("id"),
            ts=now,
            units=fill_units,
            price=fill_price,
            commission_gbp=commission_gbp,
            financing_gbp=financing_gbp,
        )
        session.add(fill)

        position = Position(
            pair=req.pair,
            side=req.side.value,
            units=fill_units,
            entry_price=fill_price,
            stop_loss=req.stop_loss_price,
            take_profit=req.take_profit_price,
            opened_at=now,
            status=PositionStatus.OPEN.value,
            opening_order_id=order.id,
        )
        session.add(position)
        await session.commit()

    trades_total.labels(pair=req.pair, side=req.side.value, session=req.session_label).inc()
    _log.info("execution.order.filled", pair=req.pair, units=fill_units, price=fill_price)
    return order


async def close_all_for_pair(pair: str, *, broker: Broker, reason: str = "") -> int:
    """Close every open position on `pair` via the broker + DB."""
    resp = await broker.close_position(pair)
    closed = 0
    now = datetime.now(tz=UTC)
    long_fill = (resp.get("longOrderFillTransaction") or {}) or None
    short_fill = (resp.get("shortOrderFillTransaction") or {}) or None
    async with get_session() as session:
        positions = (
            await session.execute(
                select(Position).where(Position.pair == pair, Position.status == PositionStatus.OPEN.value)
            )
        ).scalars().all()
        for pos in positions:
            fill = long_fill if pos.side == Side.LONG.value else short_fill
            exit_price = float((fill or {}).get("price", pos.entry_price))
            pos.exit_price = exit_price
            pos.closed_at = now
            pos.status = PositionStatus.CLOSED.value
            closed += 1
        await session.commit()
    _log.info("execution.close_all", pair=pair, count=closed, reason=reason)
    return closed
