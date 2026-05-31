from __future__ import annotations

import pytest

from fx_agent.data.oanda.rest import OandaREST


@pytest.mark.unit
@pytest.mark.parametrize(
    "pair, expected",
    [
        ("EUR_USD", 5),
        ("GBP_USD", 5),
        ("AUD_USD", 5),
        ("USD_CHF", 5),
        ("USD_CAD", 5),
        ("NZD_USD", 5),
        ("USD_JPY", 3),
        ("EUR_JPY", 3),
        ("GBP_JPY", 3),
    ],
)
def test_price_precision_per_pair(pair: str, expected: int) -> None:
    assert OandaREST._price_precision(pair) == expected


@pytest.mark.unit
def test_jpy_price_formatting_matches_oanda_displayPrecision():
    """USD_JPY at 150.456789 must be sent as '150.457', not '150.45679'."""
    prec = OandaREST._price_precision("USD_JPY")
    sl = 150.456789
    formatted = f"{sl:.{prec}f}"
    assert formatted == "150.457"


@pytest.mark.unit
def test_eur_usd_price_formatting_keeps_5dp():
    prec = OandaREST._price_precision("EUR_USD")
    sl = 1.087654321
    formatted = f"{sl:.{prec}f}"
    assert formatted == "1.08765"


@pytest.mark.unit
async def test_pricing_mid_translates_broker_rejected_to_ingestion_error():
    """OANDA returns 400 for non-existent crosses (JPY_USD, USD_GBP).
    `get_pricing_mid` must surface that as `IngestionError` so the
    inverse-pair fallback in `OandaRateProvider._direct` can fire.
    """
    from unittest.mock import AsyncMock

    from fx_agent.data.oanda.client import OandaClient
    from fx_agent.data.oanda.rest import OandaREST
    from fx_agent.exceptions import BrokerRejected, IngestionError

    client = OandaClient.__new__(OandaClient)
    client._client = None  # type: ignore[attr-defined]
    client.request = AsyncMock(  # type: ignore[method-assign]
        side_effect=BrokerRejected(
            'OANDA 400 GET /v3/.../pricing: {"errorMessage":"Invalid Instrument JPY_USD"}'
        )
    )
    rest = OandaREST(client)
    with pytest.raises(IngestionError):
        await rest.get_pricing_mid("JPY_USD")
