"""CFTC COT (Commitments of Traders) weekly downloader.

CFTC publishes COT data as weekly TXT and zipped CSV. We pull the
"Traders in Financial Futures" report which has IMM currency futures
positioning — closest to what FX traders actually look at.

The CFTC site URL layout has been stable for years; if it changes,
selectors live in one place here.
"""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel

from ...exceptions import IngestionError, TransientIngestionError
from ...logging_setup import get_logger

_log = get_logger(__name__)

# Annual TFF "short format" zip. Year-1 is current year while CFTC fills it weekly.
_COT_TFF_URL = "https://www.cftc.gov/files/dea/history/fut_fin_txt_{year}.zip"

# IMM currency futures CFTC contract market codes (Traders in Financial Futures).
COT_CONTRACTS: dict[str, str] = {
    "EUR": "EURO FX - CHICAGO MERCANTILE EXCHANGE",
    "GBP": "BRITISH POUND - CHICAGO MERCANTILE EXCHANGE",
    "JPY": "JAPANESE YEN - CHICAGO MERCANTILE EXCHANGE",
    "CHF": "SWISS FRANC - CHICAGO MERCANTILE EXCHANGE",
    "CAD": "CANADIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE",
    "AUD": "AUSTRALIAN DOLLAR - CHICAGO MERCANTILE EXCHANGE",
    "NZD": "NZ DOLLAR - CHICAGO MERCANTILE EXCHANGE",
}


class COTRow(BaseModel):
    contract: str          # e.g. "EUR"
    report_date: datetime
    non_comm_long: int
    non_comm_short: int
    non_comm_net: int
    comm_long: int
    comm_short: int
    open_interest: int
    source_url: str
    raw: dict[str, Any]


class COTClient:
    def __init__(self, timeout: float = 60.0) -> None:
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout))

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> COTClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def fetch_year(self, year: int | None = None) -> list[COTRow]:
        """Return all weekly TFF rows for the given year (default: current)."""
        y = year or datetime.now(tz=UTC).year
        url = _COT_TFF_URL.format(year=y)
        resp = await self._client.get(url)
        if resp.status_code == 404:
            # Fallback: TFF release for first weeks of the year may not exist yet
            raise IngestionError(f"COT TFF zip not yet published for {y}")
        if 500 <= resp.status_code < 600:
            raise TransientIngestionError(f"CFTC 5xx: {resp.status_code}")
        if resp.status_code >= 400:
            raise IngestionError(f"CFTC {resp.status_code}: {resp.text[:200]}")
        return list(self._parse_zip(resp.content, url))

    def _parse_zip(self, content: bytes, source_url: str) -> list[COTRow]:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            txt_names = [n for n in zf.namelist() if n.lower().endswith(".txt")]
            if not txt_names:
                raise IngestionError("COT zip has no txt file")
            with zf.open(txt_names[0]) as fh:
                text = fh.read().decode("latin-1")

        wanted_names = {v: k for k, v in COT_CONTRACTS.items()}
        out: list[COTRow] = []
        reader = csv.DictReader(io.StringIO(text))
        for row in reader:
            market_name = (row.get("Market_and_Exchange_Names") or row.get("Market and Exchange Names") or "").strip()
            if market_name not in wanted_names:
                continue
            try:
                rpt_date = datetime.strptime(
                    (row.get("Report_Date_as_YYYY-MM-DD") or row.get("Report Date as YYYY-MM-DD")).strip(),
                    "%Y-%m-%d",
                ).replace(tzinfo=UTC)
            except Exception:
                continue

            def _i(key_a: str, key_b: str) -> int:
                v = row.get(key_a) or row.get(key_b) or "0"
                try:
                    return int(float(v))
                except (TypeError, ValueError):
                    return 0

            nc_long = _i("Asset_Mgr_Positions_Long_All", "Asset Manager Longs")
            nc_short = _i("Asset_Mgr_Positions_Short_All", "Asset Manager Shorts")
            c_long = _i("Dealer_Positions_Long_All", "Dealer Longs")
            c_short = _i("Dealer_Positions_Short_All", "Dealer Shorts")
            oi = _i("Open_Interest_All", "Open Interest")
            out.append(
                COTRow(
                    contract=wanted_names[market_name],
                    report_date=rpt_date,
                    non_comm_long=nc_long,
                    non_comm_short=nc_short,
                    non_comm_net=nc_long - nc_short,
                    comm_long=c_long,
                    comm_short=c_short,
                    open_interest=oi,
                    source_url=source_url,
                    raw={k: row.get(k) for k in list(row)[:10]},
                )
            )
        if not out:
            _log.warning("cot.parse.empty", source_url=source_url)
        return out
