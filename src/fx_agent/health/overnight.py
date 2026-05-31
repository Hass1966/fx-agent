"""Overnight health check.

Composes existing primitives — broker REST, FRED client, the risk DB
tables, the equity curve — into a single structured report. Runs in
~10 seconds against the live system.

Severity tiers (mirror the alert dispatcher):
  - critical  → page (Telegram + Discord). Optionally trip kill switch.
  - warning   → message (Discord).
  - info      → noted in report, not paged.

The report is written to:
  - logs/overnight/YYYY-MM-DD.json   (per-day artefact)
  - logs/overnight.log               (rolling, one line per run)
And surfaced via /api/v1/health/overnight (latest report).
"""

from __future__ import annotations

import contextlib
import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

from sqlalchemy import desc, func, select

from ..alerts import Alert, AlertDispatcher, AlertTier
from ..config import REPO_ROOT
from ..constants import MAJOR_USD_PAIRS, PositionStatus
from ..data.fred.client import FREDClient
from ..data.oanda.rest import OandaREST
from ..db.engine import get_session
from ..db.models import (
    DrawdownState,
    EquityPoint,
    KillSwitchState,
    ModelArtifact,
    Order,
    Position,
    RiskEvent,
)
from ..exceptions import BrokerDisconnected, IngestionError
from ..logging_setup import get_logger
from ..risk.circuit_breaker import CircuitBreaker

_log = get_logger(__name__)

REPORT_DIR = REPO_ROOT / "logs" / "overnight"
ROLLING_LOG = REPO_ROOT / "logs" / "overnight.log"


# FRED daily-rate series IDs for the seven majors.
# DEX*** = USD per other-currency (so OANDA's quote convention may differ).
# We normalise everything to "mid price for the OANDA pair name".
_FRED_FX: dict[str, tuple[str, bool]] = {
    "EUR_USD": ("DEXUSEU", False),   # USD per EUR — already matches OANDA
    "GBP_USD": ("DEXUSUK", False),
    "USD_JPY": ("DEXJPUS", False),   # JPY per USD — matches OANDA USD_JPY
    "USD_CHF": ("DEXSZUS", False),
    "USD_CAD": ("DEXCAUS", False),
    "AUD_USD": ("DEXUSAL", False),
    "NZD_USD": ("DEXUSNZ", False),
}


class Severity(StrEnum):
    OK = "ok"
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


_SEVERITY_RANK = {Severity.OK: 0, Severity.INFO: 1, Severity.WARNING: 2, Severity.CRITICAL: 3}


@dataclass(slots=True)
class HealthCheck:
    """One named check inside a report."""

    name: str
    severity: Severity
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class HealthReport:
    started_at: str
    finished_at: str
    duration_s: float
    overall: Severity
    summary: str
    checks: list[HealthCheck] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # `severity` enums serialise to plain strings via StrEnum
        return d


def _max(a: Severity, b: Severity) -> Severity:
    return a if _SEVERITY_RANK[a] >= _SEVERITY_RANK[b] else b


# ---------------------------------------------------------------------------
# individual checks
# ---------------------------------------------------------------------------
async def _check_loop_heartbeat() -> HealthCheck:
    """How fresh is the latest equity_curve tick?"""
    async with get_session() as session:
        latest = await session.scalar(
            select(EquityPoint.ts).order_by(desc(EquityPoint.ts)).limit(1)
        )
    if latest is None:
        return HealthCheck("loop_heartbeat", Severity.CRITICAL,
                           "no equity ticks in DB", {})
    age = (datetime.now(tz=timezone.utc) - latest).total_seconds()
    if age > 3600:
        sev = Severity.CRITICAL
    elif age > 600:
        sev = Severity.WARNING
    else:
        sev = Severity.OK
    return HealthCheck(
        "loop_heartbeat", sev,
        f"latest equity tick was {age:.0f}s ago",
        {"latest_ts": latest.isoformat(), "age_s": age},
    )


async def _check_broker_account() -> tuple[HealthCheck, dict[str, Any] | None]:
    """Pull OANDA account summary. Returns the account dict for downstream reuse."""
    rest = OandaREST()
    try:
        try:
            acc = await rest.get_account_summary()
        except BrokerDisconnected as e:
            return HealthCheck("broker_account", Severity.CRITICAL,
                               f"OANDA auth/disconnect: {e}", {}), None
        except Exception as e:  # noqa: BLE001
            return HealthCheck("broker_account", Severity.CRITICAL,
                               f"broker account fetch failed: {e}", {}), None
        return HealthCheck(
            "broker_account", Severity.OK,
            f"OANDA NAV £{acc.nav:,.2f}, balance £{acc.balance:,.2f}",
            {
                "nav_gbp": float(acc.nav),
                "balance_gbp": float(acc.balance),
                "open_position_count": int(acc.open_position_count),
                "margin_used_gbp": float(acc.margin_used),
            },
        ), {
            "nav": float(acc.nav),
            "balance": float(acc.balance),
            "open_position_count": int(acc.open_position_count),
            "margin_used": float(acc.margin_used),
        }
    finally:
        await rest.aclose()


async def _check_balance_reconciles(broker_acc: dict[str, Any] | None) -> HealthCheck:
    """OANDA balance should be within £10 of the DB's latest cash_gbp."""
    if broker_acc is None:
        return HealthCheck("balance_reconciles", Severity.INFO,
                           "skipped — broker account unavailable", {})
    async with get_session() as session:
        latest_eq = await session.scalar(
            select(EquityPoint).order_by(desc(EquityPoint.ts)).limit(1)
        )
    if latest_eq is None:
        return HealthCheck("balance_reconciles", Severity.WARNING,
                           "no equity curve to reconcile against",
                           {"broker_balance": broker_acc["balance"]})
    diff = abs(float(latest_eq.cash_gbp) - broker_acc["balance"])
    if diff > 100:
        sev = Severity.CRITICAL
    elif diff > 10:
        sev = Severity.WARNING
    else:
        sev = Severity.OK
    return HealthCheck(
        "balance_reconciles", sev,
        f"|DB cash − broker balance| = £{diff:.2f}",
        {
            "db_cash_gbp": float(latest_eq.cash_gbp),
            "broker_balance_gbp": broker_acc["balance"],
            "diff_gbp": diff,
        },
    )


async def _check_positions_reconcile(broker_acc: dict[str, Any] | None) -> HealthCheck:
    """Per-pair, DB net units should equal OANDA net units."""
    rest = OandaREST()
    try:
        try:
            broker_pos = await rest.get_open_positions()
        except Exception as e:  # noqa: BLE001
            return HealthCheck("positions_reconcile", Severity.WARNING,
                               f"could not fetch broker positions: {e}", {})
    finally:
        await rest.aclose()

    broker_net: dict[str, int] = {}
    for p in broker_pos:
        inst = p.get("instrument")
        if not inst:
            continue
        long_u = int(float((p.get("long", {}) or {}).get("units", 0)))
        short_u = int(float((p.get("short", {}) or {}).get("units", 0)))
        broker_net[inst] = long_u + short_u

    async with get_session() as session:
        rows = (await session.execute(
            select(Position.pair, Position.side, func.sum(Position.units))
            .where(Position.status == PositionStatus.OPEN.value)
            .group_by(Position.pair, Position.side)
        )).all()
    db_net: dict[str, int] = {}
    for pair, side, total in rows:
        db_net[pair] = db_net.get(pair, 0) + (int(total) if side == "LONG" else -int(total))

    mismatches: dict[str, dict[str, int]] = {}
    for pair in set(db_net) | set(broker_net):
        d = db_net.get(pair, 0)
        b = broker_net.get(pair, 0)
        if d != b:
            mismatches[pair] = {"db_net": d, "broker_net": b}
    if not mismatches:
        return HealthCheck("positions_reconcile", Severity.OK,
                           f"DB and broker agree on {len(db_net)} pairs",
                           {"db_net": db_net, "broker_net": broker_net})
    return HealthCheck("positions_reconcile", Severity.WARNING,
                       f"{len(mismatches)} pairs mismatch DB vs broker",
                       {"mismatches": mismatches,
                        "db_net": db_net, "broker_net": broker_net})


async def _check_orphan_orders() -> HealthCheck:
    """Orders in PENDING for more than 6 hours are likely stuck."""
    cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=6)
    async with get_session() as session:
        stuck = (await session.execute(
            select(Order.id, Order.pair, Order.submitted_at, Order.status)
            .where(Order.status == "PENDING", Order.submitted_at < cutoff)
            .limit(50)
        )).all()
    if not stuck:
        return HealthCheck("orphan_orders", Severity.OK,
                           "no stuck pending orders", {"count": 0})
    return HealthCheck(
        "orphan_orders", Severity.WARNING,
        f"{len(stuck)} pending orders older than 6h",
        {"orders": [{"id": r[0], "pair": r[1], "submitted_at": r[2].isoformat()} for r in stuck]},
    )


async def _check_drawdown_state() -> HealthCheck:
    """SOFT = warn, HARD = critical (positions can't open)."""
    async with get_session() as session:
        row = await session.scalar(select(DrawdownState).where(DrawdownState.id == 1))
    if row is None:
        return HealthCheck("drawdown_state", Severity.WARNING, "no drawdown row", {})
    state = row.state
    if state == "HARD":
        sev = Severity.CRITICAL
    elif state == "SOFT":
        sev = Severity.WARNING
    else:
        sev = Severity.OK
    return HealthCheck(
        "drawdown_state", sev,
        f"drawdown state = {state}; daily {row.daily_dd_pct*100:.2f}%, monthly {row.monthly_dd_pct*100:.2f}%",
        {
            "state": state,
            "daily_dd_pct": float(row.daily_dd_pct),
            "monthly_dd_pct": float(row.monthly_dd_pct),
        },
    )


async def _check_kill_switch() -> HealthCheck:
    async with get_session() as session:
        row = await session.scalar(select(KillSwitchState).where(KillSwitchState.id == 1))
    if row is None or not row.active:
        return HealthCheck("kill_switch", Severity.OK, "kill switch off", {})
    return HealthCheck(
        "kill_switch", Severity.CRITICAL,
        f"kill switch ACTIVE: {row.reason or 'unknown reason'}",
        {"triggered_at": row.triggered_at.isoformat() if row.triggered_at else None,
         "reason": row.reason},
    )


async def _check_active_models() -> HealthCheck:
    """Every active pair should have an active ensemble model."""
    async with get_session() as session:
        rows = (await session.execute(
            select(ModelArtifact.pair).where(ModelArtifact.is_active.is_(True))
        )).all()
    active_pairs = {r[0] for r in rows}
    missing = sorted(set(MAJOR_USD_PAIRS) - active_pairs)
    if not missing:
        return HealthCheck("active_models", Severity.OK,
                           f"{len(active_pairs)} pairs have active models",
                           {"active": sorted(active_pairs)})
    sev = Severity.WARNING if len(missing) <= 2 else Severity.CRITICAL
    return HealthCheck("active_models", sev,
                       f"{len(missing)} pairs missing active models: {missing}",
                       {"missing": missing, "active": sorted(active_pairs)})


async def _check_recent_risk_events() -> HealthCheck:
    """Summarise the last 24h of risk events."""
    cutoff = datetime.now(tz=timezone.utc) - timedelta(hours=24)
    async with get_session() as session:
        rows = (await session.execute(
            select(RiskEvent).where(RiskEvent.ts >= cutoff).order_by(desc(RiskEvent.ts))
        )).scalars().all()
    if not rows:
        return HealthCheck("risk_events_24h", Severity.OK,
                           "no risk events in last 24h", {"count": 0})
    by_kind: dict[str, int] = {}
    worst = Severity.INFO
    for r in rows:
        by_kind[r.kind] = by_kind.get(r.kind, 0) + 1
        if r.severity == "critical":
            worst = _max(worst, Severity.WARNING)
    return HealthCheck(
        "risk_events_24h", worst,
        f"{len(rows)} risk events in last 24h: {by_kind}",
        {"count": len(rows), "by_kind": by_kind,
         "latest": [{"ts": r.ts.isoformat(), "kind": r.kind, "severity": r.severity, "message": r.message}
                    for r in rows[:5]]},
    )


async def _check_fred_divergence() -> HealthCheck:
    """Pull yesterday's FRED H.10 close and compare to our last OANDA bar."""
    from sqlalchemy import select

    from ..db.models import PriceBar

    fred = FREDClient()
    rest = OandaREST()
    try:
        diffs: dict[str, dict[str, float]] = {}
        flagged: list[str] = []
        try:
            cutoff = datetime.now(tz=timezone.utc) - timedelta(days=10)
            for pair, (series_id, _invert) in _FRED_FX.items():
                try:
                    obs = await fred.get_observations(series_id, start=cutoff)
                except IngestionError:
                    continue
                if not obs:
                    continue
                # Most recent non-null observation
                fred_val: float | None = None
                fred_ts = None
                for o in reversed(obs):
                    if o.value is not None:
                        fred_val = float(o.value)
                        fred_ts = o.date
                        break
                if fred_val is None or fred_val <= 0:
                    continue
                # Most recent OANDA daily bar close
                async with get_session() as session:
                    bar = await session.scalar(
                        select(PriceBar).where(
                            PriceBar.pair == pair, PriceBar.granularity == "D"
                        ).order_by(desc(PriceBar.ts)).limit(1)
                    )
                if bar is None:
                    continue
                oanda_val = float(bar.close)
                # Both should already be in the OANDA convention.
                bp = abs(oanda_val - fred_val) / fred_val * 10_000
                diffs[pair] = {
                    "oanda_close": oanda_val,
                    "fred_close": fred_val,
                    "oanda_ts": bar.ts.isoformat() if bar.ts else None,
                    "fred_ts": fred_ts.isoformat() if fred_ts else None,
                    "bps_diff": bp,
                }
                if bp > 50:
                    flagged.append(pair)
        except Exception as e:  # noqa: BLE001 — never let this block kill the report
            return HealthCheck("fred_divergence", Severity.INFO,
                               f"cross-check skipped: {e}", {})

        if not diffs:
            return HealthCheck("fred_divergence", Severity.INFO,
                               "no FRED data fetched (key missing or all empty)", {})
        if flagged:
            sev = Severity.WARNING
            msg = f"{len(flagged)} pair(s) drifted >50bp from FRED: {flagged}"
        else:
            sev = Severity.OK
            msg = f"all {len(diffs)} pairs within 50bp of FRED close"
        return HealthCheck("fred_divergence", sev, msg, {"per_pair": diffs})
    finally:
        with contextlib.suppress(Exception):
            await fred.aclose()
        with contextlib.suppress(Exception):
            await rest.aclose()


# ---------------------------------------------------------------------------
# top-level driver
# ---------------------------------------------------------------------------
async def run_overnight_check(
    *,
    alert_on_critical: bool = True,
    alert_on_ok: bool = True,
    trip_kill_switch_on_broker_disconnect: bool = False,
) -> HealthReport:
    started = datetime.now(tz=timezone.utc)
    t0 = time.monotonic()
    checks: list[HealthCheck] = []

    checks.append(await _check_loop_heartbeat())
    broker_check, broker_acc = await _check_broker_account()
    checks.append(broker_check)
    checks.append(await _check_balance_reconciles(broker_acc))
    checks.append(await _check_positions_reconcile(broker_acc))
    checks.append(await _check_orphan_orders())
    checks.append(await _check_drawdown_state())
    checks.append(await _check_kill_switch())
    checks.append(await _check_active_models())
    checks.append(await _check_recent_risk_events())
    checks.append(await _check_fred_divergence())

    overall = Severity.OK
    for c in checks:
        overall = _max(overall, c.severity)

    critical_count = sum(1 for c in checks if c.severity == Severity.CRITICAL)
    warning_count = sum(1 for c in checks if c.severity == Severity.WARNING)
    if critical_count:
        summary = f"OVERNIGHT FAIL: {critical_count} critical, {warning_count} warning"
    elif warning_count:
        summary = f"OVERNIGHT WARN: {warning_count} warning"
    else:
        summary = "OVERNIGHT OK: all checks passed"

    finished = datetime.now(tz=timezone.utc)
    report = HealthReport(
        started_at=started.isoformat(),
        finished_at=finished.isoformat(),
        duration_s=time.monotonic() - t0,
        overall=overall,
        summary=summary,
        checks=checks,
    )

    _persist(report)
    # Daily summary: route by severity.
    #   OK       -> INFO tier (daily email digest)
    #   WARNING  -> IMPORTANT tier (Discord)
    #   CRITICAL -> CRITICAL tier (Telegram + Discord — wake the operator)
    should_alert = (overall == Severity.OK and alert_on_ok) or (
        overall in (Severity.WARNING, Severity.CRITICAL) and alert_on_critical
    )
    if should_alert:
        await _alert(report)

    if trip_kill_switch_on_broker_disconnect:
        for c in checks:
            if c.name == "broker_account" and c.severity == Severity.CRITICAL:
                _log.error("overnight.tripping_kill_switch_on_broker_disconnect")
                breaker = CircuitBreaker()
                await breaker.trip(reason="overnight check: broker disconnect")
                break

    return report


def _persist(report: HealthReport) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    payload = report.as_dict()
    day = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    (REPORT_DIR / f"{day}.json").write_text(json.dumps(payload, indent=2))

    # Rolling one-line summary (so tail -f is useful)
    rolling = ROLLING_LOG
    rolling.parent.mkdir(parents=True, exist_ok=True)
    with rolling.open("a") as fh:
        fh.write(json.dumps({
            "ts": report.finished_at,
            "overall": report.overall,
            "summary": report.summary,
            "duration_s": round(report.duration_s, 2),
            "checks": [
                {"name": c.name, "severity": c.severity, "message": c.message}
                for c in report.checks
            ],
        }) + "\n")
    _log.info("overnight.report_written", overall=report.overall, summary=report.summary)


async def _alert(report: HealthReport) -> None:
    body_lines = [report.summary, ""]
    for c in report.checks:
        # OK reports include every check (the daily digest);
        # WARN/CRITICAL reports include only the non-OK lines (to keep paging tight).
        if (
            report.overall == Severity.OK
            or c.severity in (Severity.WARNING, Severity.CRITICAL)
        ):
            body_lines.append(f"[{c.severity.upper()}] {c.name}: {c.message}")
    if report.overall == Severity.CRITICAL:
        tier = AlertTier.CRITICAL
    elif report.overall == Severity.WARNING:
        tier = AlertTier.IMPORTANT
    else:
        tier = AlertTier.INFO
    with contextlib.suppress(Exception):
        await AlertDispatcher().send(
            Alert(tier=tier, title=f"fx-agent overnight: {report.summary}", body="\n".join(body_lines))
        )


def load_latest_report() -> dict[str, Any] | None:
    """Return the most recent overnight report from disk, or None."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(REPORT_DIR.glob("*.json"))
    if not files:
        return None
    try:
        return json.loads(files[-1].read_text())
    except Exception:  # noqa: BLE001
        return None
