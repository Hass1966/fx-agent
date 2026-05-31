"""OANDA REST: candles, account state, pricing snapshot, orders."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

import httpx
from pydantic import BaseModel, Field

from ...exceptions import BrokerRejected, IngestionError
from ...logging_setup import get_logger
from .client import OandaClient

_log = get_logger(__name__)


class Candle(BaseModel):
    """Single candle in OANDA shape (mid only — we don't trade on bid/ask divergence)."""

    pair: str
    granularity: str
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    complete: bool = True


class AccountSummary(BaseModel):
    id: str
    currency: str
    balance: float
    unrealised_pl: float = Field(0.0, alias="unrealizedPL")
    open_position_count: int = Field(0, alias="openPositionCount")
    margin_used: float = Field(0.0, alias="marginUsed")
    nav: float = Field(0.0, alias="NAV")
    last_transaction_id: str | None = Field(None, alias="lastTransactionID")

    class Config:
        populate_by_name = True


class OandaREST:
    """REST API surface we actually use."""

    def __init__(self, client: OandaClient | None = None) -> None:
        self._client = client or OandaClient()

    async def aclose(self) -> None:
        await self._client.aclose()

    # ---------- pricing ----------
    async def get_pricing_mid(self, instrument: str) -> float:
        """Latest mid price for one instrument. Raises IngestionError if unavailable.

        We catch both `httpx.HTTPStatusError` (legacy) and `BrokerRejected`
        (current). The client now converts 4xx into `BrokerRejected` before
        it reaches us, but either way the caller's inverse-pair fallback
        in `fx_conversion.OandaRateProvider._direct` needs to see
        `IngestionError` to know to try `<quote>_<base>`.
        """
        try:
            resp = await self._client.request(
                "GET",
                f"/v3/accounts/{self._client.account_id}/pricing",
                params={"instruments": instrument},
            )
        except httpx.HTTPStatusError as e:
            raise IngestionError(
                f"pricing unavailable for {instrument}: {e.response.status_code}"
            ) from e
        except BrokerRejected as e:
            # Most common case: OANDA returns 400 "Invalid Instrument" for
            # crosses we don't have a direct listing for (e.g. JPY_USD).
            raise IngestionError(f"pricing unavailable for {instrument}: {e}") from e
        data = resp.json()
        prices = data.get("prices") or []
        if not prices:
            raise IngestionError(f"no pricing for {instrument}")
        p = prices[0]
        bid = float(p["bids"][0]["price"])
        ask = float(p["asks"][0]["price"])
        return (bid + ask) / 2.0

    async def get_pricing_snapshot(self, instruments: Iterable[str]) -> dict[str, dict[str, float]]:
        """Return {instrument: {'bid':..., 'ask':..., 'mid':...}}."""
        names = ",".join(instruments)
        resp = await self._client.request(
            "GET",
            f"/v3/accounts/{self._client.account_id}/pricing",
            params={"instruments": names},
        )
        out: dict[str, dict[str, float]] = {}
        for p in resp.json().get("prices", []):
            bid = float(p["bids"][0]["price"])
            ask = float(p["asks"][0]["price"])
            out[p["instrument"]] = {"bid": bid, "ask": ask, "mid": (bid + ask) / 2.0}
        return out

    # ---------- candles ----------
    async def get_candles(
        self,
        pair: str,
        granularity: str = "D",
        *,
        count: int | None = 500,
        from_ts: datetime | None = None,
        to_ts: datetime | None = None,
        price: str = "M",
    ) -> list[Candle]:
        """Fetch OHLC candles. Either `count` or (`from_ts`,`to_ts`) — not both."""
        params: dict[str, Any] = {"granularity": granularity, "price": price}
        if from_ts is not None and to_ts is not None:
            params["from"] = from_ts.isoformat()
            params["to"] = to_ts.isoformat()
        elif count is not None:
            params["count"] = count
        else:
            params["count"] = 500
        resp = await self._client.request(
            "GET", f"/v3/instruments/{pair}/candles", params=params
        )
        candles: list[Candle] = []
        for c in resp.json().get("candles", []):
            mid = c.get("mid") or {}
            candles.append(
                Candle(
                    pair=pair,
                    granularity=granularity,
                    ts=datetime.fromisoformat(c["time"].replace("Z", "+00:00")),
                    open=float(mid["o"]),
                    high=float(mid["h"]),
                    low=float(mid["l"]),
                    close=float(mid["c"]),
                    volume=int(c.get("volume", 0)),
                    complete=bool(c.get("complete", True)),
                )
            )
        return candles

    # ---------- account ----------
    async def get_account_summary(self) -> AccountSummary:
        resp = await self._client.request(
            "GET", f"/v3/accounts/{self._client.account_id}/summary"
        )
        return AccountSummary(**resp.json().get("account", {}))

    async def get_open_positions(self) -> list[dict[str, Any]]:
        resp = await self._client.request(
            "GET", f"/v3/accounts/{self._client.account_id}/openPositions"
        )
        return resp.json().get("positions", [])

    async def get_open_trades(self) -> list[dict[str, Any]]:
        resp = await self._client.request(
            "GET", f"/v3/accounts/{self._client.account_id}/openTrades"
        )
        return resp.json().get("trades", [])

    # ---------- orders ----------
    @staticmethod
    def _price_precision(pair: str) -> int:
        """Decimal places OANDA accepts on order prices for this instrument.

        OANDA enforces per-instrument `displayPrecision`. The seven majors
        split cleanly: JPY pairs use 3 decimals (pip = 0.01); everything
        else uses 5 (pip = 0.0001). Sending a higher-precision price for
        a JPY pair gets a 400 Bad Request from /v3/.../orders.
        """
        return 3 if "JPY" in pair.upper() else 5

    async def submit_market_order(
        self,
        pair: str,
        units: int,
        *,
        stop_loss_price: float | None = None,
        take_profit_price: float | None = None,
        client_extensions_id: str | None = None,
    ) -> dict[str, Any]:
        """Submit a market order. Positive units = long, negative = short."""
        prec = self._price_precision(pair)
        order: dict[str, Any] = {
            "type": "MARKET",
            "instrument": pair,
            "units": str(units),
            "timeInForce": "FOK",
            "positionFill": "DEFAULT",
        }
        if stop_loss_price is not None:
            order["stopLossOnFill"] = {
                "price": f"{stop_loss_price:.{prec}f}", "timeInForce": "GTC",
            }
        if take_profit_price is not None:
            order["takeProfitOnFill"] = {
                "price": f"{take_profit_price:.{prec}f}", "timeInForce": "GTC",
            }
        if client_extensions_id is not None:
            order["clientExtensions"] = {"id": client_extensions_id}

        resp = await self._client.request(
            "POST",
            f"/v3/accounts/{self._client.account_id}/orders",
            json={"order": order},
        )
        data = resp.json()
        if "orderRejectTransaction" in data:
            reason = data["orderRejectTransaction"].get("rejectReason", "UNKNOWN")
            raise BrokerRejected(f"OANDA rejected order: {reason}")
        return data

    async def close_position(self, pair: str, *, long: bool = True, short: bool = True) -> dict[str, Any]:
        body: dict[str, Any] = {}
        if long:
            body["longUnits"] = "ALL"
        if short:
            body["shortUnits"] = "ALL"
        resp = await self._client.request(
            "PUT",
            f"/v3/accounts/{self._client.account_id}/positions/{pair}/close",
            json=body,
        )
        return resp.json()
