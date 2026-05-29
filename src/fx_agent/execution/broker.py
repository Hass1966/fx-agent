"""Thin Broker facade around OANDA REST.

Keeps the rest of the execution layer free of httpx specifics so we can
mock it in tests and (eventually) swap brokers without leaking the change.
"""

from __future__ import annotations

from typing import Any

from ..data.oanda.rest import OandaREST
from ..logging_setup import get_logger

_log = get_logger(__name__)


class Broker:
    def __init__(self, rest: OandaREST | None = None) -> None:
        self._rest = rest or OandaREST()

    async def aclose(self) -> None:
        await self._rest.aclose()

    async def account(self) -> dict[str, Any]:
        return (await self._rest.get_account_summary()).model_dump()

    async def pricing(self, pairs: list[str]) -> dict[str, dict[str, float]]:
        return await self._rest.get_pricing_snapshot(pairs)

    async def submit_market(
        self,
        *,
        pair: str,
        units: int,
        stop_loss_price: float | None,
        take_profit_price: float | None,
        client_extensions_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._rest.submit_market_order(
            pair,
            units,
            stop_loss_price=stop_loss_price,
            take_profit_price=take_profit_price,
            client_extensions_id=client_extensions_id,
        )

    async def close_position(self, pair: str) -> dict[str, Any]:
        return await self._rest.close_position(pair)

    async def open_positions(self) -> list[dict[str, Any]]:
        return await self._rest.get_open_positions()
