"""Macro calendar scraper.

ForexFactory exposes a weekly JSON file (the same one their widget uses)
that we consume preferentially. If unreachable, we fall back to an HTML
parse of the public weekly view.

Selectors are kept here so they're easy to fix when the layout changes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel

from ...exceptions import IngestionError
from ...logging_setup import get_logger

_log = get_logger(__name__)

_FF_JSON = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

# Currency code -> our internal ISO (FF uses uppercase ISO already).
SUPPORTED_CCYS = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}


class CalendarEvent(BaseModel):
    source: str
    external_id: str
    ts: datetime
    currency: str
    name: str
    impact: str | None = None
    forecast: float | None = None
    previous: float | None = None
    actual: float | None = None
    raw: dict[str, Any] = {}


class CalendarClient:
    def __init__(self, timeout: float = 30.0) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers={"User-Agent": "fx-agent/0.1 (paper trading research)"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> CalendarClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.aclose()

    async def fetch_this_week(self) -> list[CalendarEvent]:
        try:
            return await self._fetch_json()
        except Exception as e:
            _log.warning("calendar.json_fallback", error=str(e))
            return await self._fetch_html()

    async def _fetch_json(self) -> list[CalendarEvent]:
        resp = await self._client.get(_FF_JSON)
        if resp.status_code >= 400:
            raise IngestionError(f"FF JSON {resp.status_code}")
        out: list[CalendarEvent] = []
        for row in resp.json():
            ccy = (row.get("country") or "").upper()
            if ccy not in SUPPORTED_CCYS:
                continue
            ts_raw = row.get("date") or row.get("dateTime") or row.get("timestamp")
            if not ts_raw:
                continue
            try:
                ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            except ValueError:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=UTC)
            ext_id = f"{ccy}-{row.get('title','')}-{ts.isoformat()}"
            out.append(
                CalendarEvent(
                    source="forexfactory_json",
                    external_id=ext_id,
                    ts=ts,
                    currency=ccy,
                    name=row.get("title", ""),
                    impact=row.get("impact"),
                    forecast=_safe_float(row.get("forecast")),
                    previous=_safe_float(row.get("previous")),
                    actual=_safe_float(row.get("actual")),
                    raw=row,
                )
            )
        return out

    async def _fetch_html(self) -> list[CalendarEvent]:
        # Minimal HTML fallback — selectors here are best-effort and may
        # need maintenance; we log loudly when no rows are produced.
        resp = await self._client.get("https://www.forexfactory.com/calendar")
        soup = BeautifulSoup(resp.text, "lxml")
        rows = soup.select("tr.calendar__row")
        out: list[CalendarEvent] = []
        date_anchor = datetime.now(tz=UTC).date()
        for r in rows:
            ccy_el = r.select_one(".calendar__currency")
            title_el = r.select_one(".calendar__event-title")
            if not ccy_el or not title_el:
                continue
            ccy = ccy_el.get_text(strip=True).upper()
            if ccy not in SUPPORTED_CCYS:
                continue
            title = title_el.get_text(strip=True)
            time_el = r.select_one(".calendar__time")
            time_text = (time_el.get_text(strip=True) if time_el else "") or ""
            ts = _parse_time_on_date(time_text, date_anchor) or datetime.combine(
                date_anchor, datetime.min.time(), tzinfo=UTC
            )
            ext_id = f"{ccy}-{title}-{ts.isoformat()}"
            out.append(
                CalendarEvent(
                    source="forexfactory_html",
                    external_id=ext_id,
                    ts=ts,
                    currency=ccy,
                    name=title,
                    impact=None,
                    raw={"html_text": r.get_text(" ", strip=True)[:200]},
                )
            )
        if not out:
            _log.warning("calendar.html.empty")
        return out


def _safe_float(v: Any) -> float | None:
    if v in (None, "", "-"):
        return None
    try:
        return float(str(v).replace("%", "").replace(",", ""))
    except (TypeError, ValueError):
        return None


def _parse_time_on_date(text: str, anchor) -> datetime | None:
    text = text.strip()
    if not text or text.lower() in {"all day", "tentative"}:
        return None
    for fmt in ("%I:%M%p", "%H:%M"):
        try:
            t = datetime.strptime(text.replace(" ", ""), fmt).time()
            return datetime.combine(anchor, t, tzinfo=UTC)
        except ValueError:
            continue
    return None
