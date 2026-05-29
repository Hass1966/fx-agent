"""Persistence-side data flows.

Each function here:
  1. Calls a typed client to fetch fresh records.
  2. Upserts into the relevant table via SQLAlchemy.
  3. Emits Prometheus counters and structured logs.

These are plain async functions; `scheduling/flows.py` wraps them with
Prefect `@flow` decorators so they can be deployed on a schedule.
"""

from __future__ import annotations

import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from ..config import get_settings
from ..constants import MAJOR_USD_PAIRS
from ..db.engine import get_session
from ..db.models import (
    CBStatement,
    COTReport,
    MacroEvent,
    PriceBar,
)
from ..exceptions import IngestionError
from ..logging_setup import get_logger
from ..metrics import ingest_duration_seconds, ingest_runs_total
from .calendar.client import CalendarClient
from .central_banks import BANKS
from .cot.client import COTClient
from .fred.client import FREDClient
from .fred.series import FRED_SERIES_MACRO
from .oanda.rest import OandaREST

_log = get_logger(__name__)


# ---------- prices ----------
async def ingest_prices(
    pairs: Iterable[str] | None = None,
    *,
    granularity: str = "D",
    count: int = 500,
) -> int:
    pairs = list(pairs) if pairs else list(MAJOR_USD_PAIRS)
    rest = OandaREST()
    inserted = 0
    started = time.monotonic()
    try:
        async with get_session() as session:
            for pair in pairs:
                try:
                    candles = await rest.get_candles(pair, granularity=granularity, count=count)
                except IngestionError as e:
                    _log.warning("prices.fetch_failed", pair=pair, error=str(e))
                    continue
                if not candles:
                    continue
                stmt = insert(PriceBar).values(
                    [
                        {
                            "pair": c.pair,
                            "granularity": c.granularity,
                            "ts": c.ts,
                            "open": c.open,
                            "high": c.high,
                            "low": c.low,
                            "close": c.close,
                            "volume": c.volume,
                            "complete": c.complete,
                        }
                        for c in candles
                    ]
                ).on_conflict_do_update(
                    constraint="uq_price_bar",
                    set_={"close": insert(PriceBar).excluded.close,
                          "high": insert(PriceBar).excluded.high,
                          "low": insert(PriceBar).excluded.low,
                          "open": insert(PriceBar).excluded.open,
                          "volume": insert(PriceBar).excluded.volume,
                          "complete": insert(PriceBar).excluded.complete},
                )
                await session.execute(stmt)
                inserted += len(candles)
                _log.info("prices.upserted", pair=pair, count=len(candles))
            await session.commit()
        ingest_runs_total.labels(source="oanda", outcome="ok").inc()
        return inserted
    except Exception as e:  # pragma: no cover
        ingest_runs_total.labels(source="oanda", outcome="error").inc()
        _log.error("prices.ingest_failed", error=str(e))
        raise
    finally:
        ingest_duration_seconds.labels(source="oanda").observe(time.monotonic() - started)
        await rest.aclose()


# ---------- FRED macro ----------
async def ingest_fred_macro(years_back: int = 5) -> int:
    settings = get_settings()
    if not settings.fred_api_key.get_secret_value():
        _log.warning("fred.skipped_no_key")
        return 0
    start = datetime.now(tz=UTC) - timedelta(days=365 * years_back)
    fred = FREDClient()
    rows = 0
    started = time.monotonic()
    try:
        async with get_session() as session:
            for series_id, label in FRED_SERIES_MACRO.items():
                try:
                    obs = await fred.get_observations(series_id, start=start)
                except IngestionError as e:
                    _log.warning("fred.fetch_failed", series=series_id, error=str(e))
                    continue
                # store as MacroEvent rows — each release as one event row
                payload = [
                    {
                        "source": "fred",
                        "external_id": f"{series_id}@{o.date.isoformat()}",
                        "ts": o.date.replace(tzinfo=UTC) if o.date.tzinfo is None else o.date,
                        "currency": _ccy_for_series(series_id),
                        "name": label,
                        "impact": None,
                        "actual": o.value,
                        "raw": {"series_id": series_id},
                    }
                    for o in obs
                    if o.value is not None
                ]
                if not payload:
                    continue
                stmt = insert(MacroEvent).values(payload).on_conflict_do_nothing(
                    constraint="uq_macro_event_source_id"
                )
                await session.execute(stmt)
                rows += len(payload)
            await session.commit()
        ingest_runs_total.labels(source="fred", outcome="ok").inc()
        return rows
    except Exception:
        ingest_runs_total.labels(source="fred", outcome="error").inc()
        raise
    finally:
        ingest_duration_seconds.labels(source="fred").observe(time.monotonic() - started)
        await fred.aclose()


def _ccy_for_series(series_id: str) -> str:
    sid = series_id.upper()
    if sid.startswith("ECB"):
        return "EUR"
    if sid.startswith("IRSTCB01GB"):
        return "GBP"
    if sid.startswith("IRSTCB01JP"):
        return "JPY"
    return "USD"


# ---------- COT ----------
async def ingest_cot() -> int:
    cot = COTClient()
    started = time.monotonic()
    try:
        rows = await cot.fetch_year()
        if not rows:
            ingest_runs_total.labels(source="cot", outcome="empty").inc()
            return 0
        async with get_session() as session:
            payload = [
                {
                    "contract": r.contract,
                    "report_date": r.report_date,
                    "non_comm_long": r.non_comm_long,
                    "non_comm_short": r.non_comm_short,
                    "non_comm_net": r.non_comm_net,
                    "comm_long": r.comm_long,
                    "comm_short": r.comm_short,
                    "open_interest": r.open_interest,
                    "raw": r.raw,
                    "source_url": r.source_url,
                }
                for r in rows
            ]
            stmt = insert(COTReport).values(payload).on_conflict_do_nothing(
                constraint="uq_cot_contract_date"
            )
            await session.execute(stmt)
            await session.commit()
        ingest_runs_total.labels(source="cot", outcome="ok").inc()
        return len(rows)
    except Exception:
        ingest_runs_total.labels(source="cot", outcome="error").inc()
        raise
    finally:
        ingest_duration_seconds.labels(source="cot").observe(time.monotonic() - started)
        await cot.aclose()


# ---------- Calendar ----------
async def ingest_calendar() -> int:
    cal = CalendarClient()
    started = time.monotonic()
    try:
        evs = await cal.fetch_this_week()
        if not evs:
            ingest_runs_total.labels(source="calendar", outcome="empty").inc()
            return 0
        async with get_session() as session:
            payload = [
                {
                    "source": e.source,
                    "external_id": e.external_id,
                    "ts": e.ts,
                    "currency": e.currency,
                    "name": e.name,
                    "impact": e.impact,
                    "forecast": e.forecast,
                    "previous": e.previous,
                    "actual": e.actual,
                    "surprise": (
                        (e.actual - e.forecast)
                        if (e.actual is not None and e.forecast is not None)
                        else None
                    ),
                    "raw": e.raw,
                }
                for e in evs
            ]
            stmt = insert(MacroEvent).values(payload).on_conflict_do_nothing(
                constraint="uq_macro_event_source_id"
            )
            await session.execute(stmt)
            await session.commit()
        ingest_runs_total.labels(source="calendar", outcome="ok").inc()
        return len(evs)
    except Exception:
        ingest_runs_total.labels(source="calendar", outcome="error").inc()
        raise
    finally:
        ingest_duration_seconds.labels(source="calendar").observe(time.monotonic() - started)
        await cal.aclose()


# ---------- Central banks ----------
async def ingest_central_banks(since_days: int = 365) -> int:
    """Scrape each bank's listing, fetch bodies for new statements only."""
    since = datetime.now(tz=UTC) - timedelta(days=since_days)
    inserted = 0
    started = time.monotonic()
    try:
        async with get_session() as session:
            for code, klass in BANKS.items():
                async with klass() as scraper:
                    try:
                        metas = await scraper.list_statements(since=since, limit=10)
                    except Exception as e:
                        _log.warning("cb.list_failed", bank=code, error=str(e))
                        continue
                    for m in metas:
                        # skip if already present
                        existing = await session.scalar(
                            select(CBStatement.id).where(
                                CBStatement.bank == m.bank, CBStatement.url == m.url
                            )
                        )
                        if existing is not None:
                            continue
                        try:
                            body = await scraper.fetch_body(m)
                        except Exception as e:
                            _log.warning("cb.fetch_failed", bank=code, url=m.url, error=str(e))
                            continue
                        if not body or len(body) < 200:
                            continue
                        stmt = CBStatement(
                            bank=m.bank,
                            kind=m.kind,
                            title=m.title,
                            url=m.url,
                            published_at=m.published_at,
                            fetched_at=datetime.now(tz=UTC),
                            body=body,
                            extracted=None,
                        )
                        session.add(stmt)
                        inserted += 1
            await session.commit()
        ingest_runs_total.labels(source="cb", outcome="ok").inc()
        return inserted
    except Exception:
        ingest_runs_total.labels(source="cb", outcome="error").inc()
        raise
    finally:
        ingest_duration_seconds.labels(source="cb").observe(time.monotonic() - started)


# ---------- composite ----------
async def ingest_all() -> dict[str, int]:
    """Run every ingest sequentially; never raise — partial success is fine."""
    out: dict[str, int] = {}
    for name, fn in (
        ("prices", ingest_prices),
        ("fred", ingest_fred_macro),
        ("cot", ingest_cot),
        ("calendar", ingest_calendar),
        ("central_banks", ingest_central_banks),
    ):
        try:
            out[name] = await fn()
        except Exception as e:
            _log.error("ingest_all.subtask_failed", task=name, error=str(e))
            out[name] = -1
    return out
