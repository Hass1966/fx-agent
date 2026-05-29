"""OANDA pricing-stream consumer.

OANDA streams newline-delimited JSON over a long-lived HTTP connection.
We consume it as an async iterator and dispatch each tick to a callback.
The kill-switch wires into this: any disconnect triggers position flatten.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress
from typing import Any

from ...config import get_settings
from ...exceptions import BrokerDisconnected
from ...logging_setup import get_logger
from ...metrics import broker_disconnects_total
from .client import OandaClient

_log = get_logger(__name__)


class OandaStream:
    def __init__(self, client: OandaClient | None = None) -> None:
        self._client = client or OandaClient(stream=True, timeout=60.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def stream_prices(
        self,
        instruments: list[str],
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield each price tick / heartbeat from OANDA.

        The caller is responsible for distinguishing tick vs heartbeat by
        looking at the `type` field of the yielded dict.
        """
        settings = get_settings()
        params = {"instruments": ",".join(instruments)}
        url = f"/v3/accounts/{settings.oanda_account_id}/pricing/stream"
        try:
            async with self._client.raw.stream("GET", url, params=params) as resp:
                if resp.status_code != 200:
                    raise BrokerDisconnected(
                        f"stream HTTP {resp.status_code}: {await resp.aread()!r}"
                    )
                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        _log.warning("oanda.stream.malformed_line", line=line[:200])
        except Exception as e:
            broker_disconnects_total.inc()
            _log.error("oanda.stream.disconnected", error=str(e))
            raise BrokerDisconnected(str(e)) from e

    async def run(
        self,
        instruments: list[str],
        on_tick: Callable[[dict[str, Any]], Awaitable[None]],
        on_disconnect: Callable[[BrokerDisconnected], Awaitable[None]] | None = None,
    ) -> None:
        """Driver: stream forever, invoking callbacks. Cancel via task cancel."""
        try:
            async for msg in self.stream_prices(instruments):
                with suppress(Exception):
                    await on_tick(msg)
        except BrokerDisconnected as e:
            if on_disconnect is not None:
                await on_disconnect(e)
            raise
