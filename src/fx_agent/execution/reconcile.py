"""Broker-truth reconciliation.

The DB is authoritative for *intent* (orders we submitted) but the broker
is authoritative for *reality* (what actually fills + sits open). On each
tick we cross-check that our `positions` table matches what OANDA shows.
"""

from __future__ import annotations

from sqlalchemy import select

from ..constants import PositionStatus
from ..db.engine import get_session
from ..db.models import Position
from ..logging_setup import get_logger
from .broker import Broker

_log = get_logger(__name__)


async def reconcile_positions(broker: Broker) -> dict[str, str]:
    """Compare DB open positions to broker open positions. Log any drift."""
    broker_pos = await broker.open_positions()
    broker_units: dict[str, int] = {}
    for p in broker_pos:
        long_units = int(float((p.get("long") or {}).get("units", 0)))
        short_units = int(float((p.get("short") or {}).get("units", 0)))
        broker_units[p["instrument"]] = long_units + short_units

    async with get_session() as session:
        rows = (
            await session.execute(
                select(Position.pair, Position.side, Position.units).where(
                    Position.status == PositionStatus.OPEN.value
                )
            )
        ).all()
    db_units: dict[str, int] = {}
    for pair, side, units in rows:
        db_units[pair] = db_units.get(pair, 0) + (units if side == "LONG" else -units)

    drift: dict[str, str] = {}
    for pair in set(db_units) | set(broker_units):
        d = db_units.get(pair, 0)
        b = broker_units.get(pair, 0)
        if d != b:
            drift[pair] = f"db={d} broker={b}"
            _log.warning("reconcile.drift", pair=pair, db_units=d, broker_units=b)
    return drift
