"""GBP conversion utilities.

This is the *one* place where multi-currency arithmetic happens. Getting
this wrong is the #1 source of bugs in cross-currency trading systems —
so everything that touches P&L, risk, or sizing routes through these
functions.

# Mental model
The OANDA practice account base currency is GBP. A position in EUR_USD
sized in units is denominated as follows:
    - 1 unit of EUR_USD = long 1 EUR, short 1 USD
    - P&L per pip is in the *quote* currency (USD here)
    - We then convert quote-ccy P&L into GBP using the relevant cross.

Cross rates are fetched from OANDA pricing (mid). We cache the latest
mid per cross for a short TTL — for daily-bar trading this is overkill,
but it keeps the GBP-conversion code consistent with intraday should we
extend it later.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from ..constants import BASE_CURRENCY, PAIR_QUOTE_CCY
from ..exceptions import IngestionError
from ..logging_setup import get_logger

_log = get_logger(__name__)


@dataclass(slots=True)
class CachedRate:
    rate: float
    fetched_at: float    # epoch seconds


class FXConverter:
    """Convert quote-currency amounts to GBP.

    Thread-safe via asyncio lock; per-cross TTL cache to avoid hammering
    OANDA pricing endpoint on every P&L update.
    """

    def __init__(self, rate_provider: RateProvider, ttl_seconds: float = 30.0) -> None:
        self._provider = rate_provider
        self._ttl = ttl_seconds
        self._cache: dict[tuple[str, str], CachedRate] = {}
        self._lock = asyncio.Lock()

    async def to_gbp(self, amount: float, quote_ccy: str) -> float:
        """Convert `amount` of `quote_ccy` into GBP at current cross rate."""
        if quote_ccy == BASE_CURRENCY:
            return amount
        rate = await self._get_rate(quote_ccy, BASE_CURRENCY)
        return amount * rate

    async def pip_value_gbp(self, pair: str, units: int, pip_size: float) -> float:
        """Value of one pip move on a `units`-size position, in GBP.

        For EUR_USD with units=10000 and pip_size=0.0001:
          - one-pip move in price = 10000 * 0.0001 = 1.00 USD
          - then convert USD -> GBP
        """
        quote_ccy = PAIR_QUOTE_CCY[pair]
        pip_value_quote = abs(units) * pip_size
        return await self.to_gbp(pip_value_quote, quote_ccy)

    async def position_notional_gbp(
        self, pair: str, units: int, current_price: float
    ) -> float:
        """Notional GBP value of an open position at `current_price`.

        For USD_JPY units=10000 at 150.0:
          - notional in quote (JPY) = 10000 * 150.0 = 1_500_000 JPY
          - then convert JPY -> GBP
        """
        quote_ccy = PAIR_QUOTE_CCY[pair]
        notional_quote = abs(units) * current_price
        return await self.to_gbp(notional_quote, quote_ccy)

    async def _get_rate(self, from_ccy: str, to_ccy: str) -> float:
        if from_ccy == to_ccy:
            return 1.0
        key = (from_ccy, to_ccy)
        now = time.monotonic()
        async with self._lock:
            cached = self._cache.get(key)
            if cached is not None and (now - cached.fetched_at) < self._ttl:
                return cached.rate
            rate = await self._provider.get_rate(from_ccy, to_ccy)
            if rate <= 0:
                raise IngestionError(f"non-positive FX rate for {from_ccy}->{to_ccy}: {rate}")
            self._cache[key] = CachedRate(rate=rate, fetched_at=now)
            return rate


class RateProvider:
    """Abstract interface for cross-rate lookup."""

    async def get_rate(self, from_ccy: str, to_ccy: str) -> float:
        raise NotImplementedError


class StaticRateProvider(RateProvider):
    """Used in tests and as a fallback when OANDA pricing is unavailable."""

    def __init__(self, rates: dict[tuple[str, str], float]) -> None:
        self._rates = rates

    async def get_rate(self, from_ccy: str, to_ccy: str) -> float:
        try:
            return self._rates[(from_ccy, to_ccy)]
        except KeyError:
            # try inverse
            try:
                return 1.0 / self._rates[(to_ccy, from_ccy)]
            except KeyError as e:
                raise IngestionError(
                    f"StaticRateProvider has no rate for {from_ccy}->{to_ccy}"
                ) from e


class OandaRateProvider(RateProvider):
    """Resolve cross rates via OANDA pricing.

    Strategy: for any currency pair (A,B) where neither is USD, we route
    through USD: A->USD then USD->B. This works for all G10 crosses and
    avoids needing every possible OANDA instrument.
    """

    def __init__(self, oanda_client: OandaREST) -> None:
        self._oanda = oanda_client

    async def get_rate(self, from_ccy: str, to_ccy: str) -> float:
        if from_ccy == "USD" or to_ccy == "USD":
            return await self._direct(from_ccy, to_ccy)
        # route via USD
        f_to_usd = await self._direct(from_ccy, "USD")
        usd_to_t = await self._direct("USD", to_ccy)
        return f_to_usd * usd_to_t

    async def _direct(self, from_ccy: str, to_ccy: str) -> float:
        """Mid price of `to_ccy` quoted in units of `from_ccy`."""
        if from_ccy == to_ccy:
            return 1.0
        # OANDA's instrument naming uses underscore; e.g. GBP_USD means
        # "USD priced in GBP per 1 GBP". Mid of GBP_USD = USD per GBP.
        # So: 1 GBP = mid USD.
        candidates = [(f"{from_ccy}_{to_ccy}", False), (f"{to_ccy}_{from_ccy}", True)]
        for name, invert in candidates:
            try:
                mid = await self._oanda.get_pricing_mid(name)
            except IngestionError:
                continue
            return (1.0 / mid) if invert else mid
        raise IngestionError(f"no OANDA instrument for {from_ccy}_{to_ccy}")


# forward type-only import for type checkers
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .oanda.rest import OandaREST
