"""Dashboard aggregator — one fast endpoint, many widgets.

Hit `/api/v1/dashboard` every 5s from the frontend; everything renders
from one payload (KPI tiles, signal heatmap, position table, risk
gauges, today's decision breakdown, heartbeat). Avoids the
"7-different-endpoints-per-page-refresh" thrash.

Each sub-query is bounded; the total round-trip stays well under 100ms
on this NUC.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter
from sqlalchemy import desc, func, select, text as sql_text
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import get_settings
from ...constants import MAJOR_USD_PAIRS, PAIR_BASE_CCY, PAIR_QUOTE_CCY, PositionStatus
from ...db.models import (
    Decision,
    DecisionStep,
    DrawdownState,
    EquityPoint,
    KillSwitchState,
    ModelArtifact,
    Position,
    Prediction,
    PredictionOutcome,
    RiskConfig,
    RiskEvent,
)
from ..deps import SessionDep

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


async def _kpi_equity(session: AsyncSession) -> dict[str, Any]:
    latest = await session.scalar(
        select(EquityPoint).order_by(desc(EquityPoint.ts)).limit(1)
    )
    if latest is None:
        return {
            "equity_gbp": None, "cash_gbp": None, "open_pnl_gbp": 0.0,
            "delta_24h_gbp": 0.0, "delta_24h_pct": 0.0,
            "drawdown_pct": 0.0, "last_ts": None,
        }
    cutoff = latest.ts - timedelta(hours=24)
    prior = await session.scalar(
        select(EquityPoint)
        .where(EquityPoint.ts <= cutoff)
        .order_by(desc(EquityPoint.ts))
        .limit(1)
    )
    delta = (
        float(latest.equity_gbp - prior.equity_gbp) if prior is not None else 0.0
    )
    pct = (delta / float(prior.equity_gbp) if prior and prior.equity_gbp else 0.0)
    return {
        "equity_gbp": float(latest.equity_gbp),
        "cash_gbp": float(latest.cash_gbp),
        "open_pnl_gbp": float(latest.open_pnl_gbp),
        "delta_24h_gbp": delta,
        "delta_24h_pct": pct,
        "drawdown_pct": float(latest.drawdown_pct),
        "last_ts": latest.ts.isoformat(),
    }


async def _kpi_positions(session: AsyncSession) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(Position).where(Position.status == PositionStatus.OPEN.value)
        )
    ).scalars().all()
    total_unrealised = sum(float(p.unrealised_gbp or 0.0) for p in rows)
    by_pair: dict[str, dict[str, Any]] = {}
    for p in rows:
        slot = by_pair.setdefault(p.pair, {"count": 0, "net_units": 0, "unrealised_gbp": 0.0})
        slot["count"] += 1
        slot["net_units"] += int(p.units) * (1 if p.side == "LONG" else -1)
        slot["unrealised_gbp"] += float(p.unrealised_gbp or 0.0)
    return {
        "open_count": len(rows),
        "total_unrealised_gbp": total_unrealised,
        "open_pairs": sorted(by_pair),
        "by_pair": by_pair,
    }


async def _kpi_decisions_today(session: AsyncSession) -> dict[str, Any]:
    """Counts by outcome from local midnight (UTC) onwards."""
    midnight = datetime.now(tz=timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (
        await session.execute(
            select(
                Decision.outcome,
                func.count(Decision.id),
            )
            .where(Decision.ts >= midnight)
            .group_by(Decision.outcome)
        )
    ).all()
    out: dict[str, int] = {"OPEN": 0, "CLOSE": 0, "HOLD": 0, "REJECT": 0}
    total = 0
    for outcome, n in rows:
        out[outcome] = int(n)
        total += int(n)
    return {"total": total, "by_outcome": out, "since": midnight.isoformat()}


async def _kpi_heartbeat(session: AsyncSession) -> dict[str, Any]:
    latest_eq = await session.scalar(
        select(EquityPoint.ts).order_by(desc(EquityPoint.ts)).limit(1)
    )
    latest_dec = await session.scalar(
        select(Decision.ts).order_by(desc(Decision.ts)).limit(1)
    )
    now = datetime.now(tz=timezone.utc)
    seconds_since_tick = (
        (now - latest_eq).total_seconds() if latest_eq is not None else None
    )
    seconds_since_decision = (
        (now - latest_dec).total_seconds() if latest_dec is not None else None
    )
    healthy = bool(
        seconds_since_tick is not None and seconds_since_tick < 180
    )
    return {
        "latest_equity_ts": latest_eq.isoformat() if latest_eq else None,
        "latest_decision_ts": latest_dec.isoformat() if latest_dec else None,
        "seconds_since_tick": seconds_since_tick,
        "seconds_since_decision": seconds_since_decision,
        "healthy": healthy,
    }


async def _signal_grid(session: AsyncSession) -> list[dict[str, Any]]:
    """Latest prediction per pair plus the model + position context."""
    pairs = list(MAJOR_USD_PAIRS)
    rows = (
        await session.execute(
            select(Prediction)
            .where(Prediction.pair.in_(pairs))
            .order_by(desc(Prediction.ts))
            .limit(len(pairs) * 4)
        )
    ).scalars().all()
    latest_by_pair: dict[str, Prediction] = {}
    for r in rows:
        latest_by_pair.setdefault(r.pair, r)

    # Live position state per pair, used to render side dots / lock badges
    open_rows = (
        await session.execute(
            select(Position.pair, Position.side, func.sum(Position.units))
            .where(Position.status == PositionStatus.OPEN.value)
            .group_by(Position.pair, Position.side)
        )
    ).all()
    open_by_pair: dict[str, dict[str, int]] = {}
    for pair, side, total in open_rows:
        slot = open_by_pair.setdefault(pair, {"LONG": 0, "SHORT": 0})
        slot[side] = int(total or 0)

    # Per-pair hit rate from prediction_outcomes (last 30 days).
    # The loop writes many predictions per day, all resolving against the
    # same next-day bar — counting every row would let a single day's
    # lean dominate. Instead we take the LAST prediction per (pair, day),
    # i.e. the model's end-of-day call, and average correctness over days.
    cutoff = datetime.now(tz=timezone.utc) - timedelta(days=30)
    hit_rows = (await session.execute(sql_text("""
        SELECT pair, COUNT(*) AS n, SUM(correct::int) AS hits
        FROM (
            SELECT DISTINCT ON (pair, prediction_ts::date)
                pair, prediction_ts::date AS d, correct
            FROM prediction_outcomes
            WHERE prediction_ts >= :cutoff
              AND pair = ANY(:pairs)
            ORDER BY pair, prediction_ts::date, prediction_ts DESC
        ) AS daily
        GROUP BY pair
    """), {"cutoff": cutoff, "pairs": pairs})).all()
    hit_by_pair: dict[str, dict[str, int]] = {}
    for pair, n, hits in hit_rows:
        hit_by_pair[pair] = {"n": int(n or 0), "hits": int(hits or 0)}

    out: list[dict[str, Any]] = []
    for pair in pairs:
        pred = latest_by_pair.get(pair)
        components = pred.feature_attribution or {} if pred else {}
        stats = hit_by_pair.get(pair, {"n": 0, "hits": 0})
        hit_rate = (stats["hits"] / stats["n"]) if stats["n"] > 0 else None
        out.append({
            "pair": pair,
            "base_ccy": PAIR_BASE_CCY[pair],
            "quote_ccy": PAIR_QUOTE_CCY[pair],
            "prob_up": float(pred.prob_up) if pred else 0.5,
            "confidence": float(pred.confidence) if pred else 0.0,
            "ts": pred.ts.isoformat() if pred else None,
            "components": {
                k: float(v)
                for k, v in components.items()
                if isinstance(v, (int, float))
            } if components else {},
            "open_long_units": open_by_pair.get(pair, {}).get("LONG", 0),
            "open_short_units": open_by_pair.get(pair, {}).get("SHORT", 0),
            "hit_rate_30d": hit_rate,
            "outcomes_30d": stats["n"],
        })
    return out


async def _open_positions(session: AsyncSession) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(Position)
            .where(Position.status == PositionStatus.OPEN.value)
            .order_by(desc(Position.opened_at))
        )
    ).scalars().all()
    return [
        {
            "id": p.id, "pair": p.pair, "side": p.side, "units": int(p.units),
            "entry_price": float(p.entry_price),
            "stop_loss": float(p.stop_loss) if p.stop_loss is not None else None,
            "take_profit": float(p.take_profit) if p.take_profit is not None else None,
            "opened_at": p.opened_at.isoformat(),
            "unrealised_gbp": float(p.unrealised_gbp) if p.unrealised_gbp is not None else None,
        }
        for p in rows
    ]


async def _risk_state(session: AsyncSession) -> dict[str, Any]:
    dd = await session.scalar(select(DrawdownState).where(DrawdownState.id == 1))
    ks = await session.scalar(select(KillSwitchState).where(KillSwitchState.id == 1))
    limits = {
        r.key: r.value
        for r in (await session.execute(select(RiskConfig))).scalars().all()
    }
    # Most-recent risk event (e.g. "circuit_breaker_tripped")
    last_event = await session.scalar(
        select(RiskEvent).order_by(desc(RiskEvent.ts)).limit(1)
    )
    return {
        "drawdown": {
            "state": dd.state if dd else "NORMAL",
            "daily_dd_pct": float(dd.daily_dd_pct) if dd else 0.0,
            "monthly_dd_pct": float(dd.monthly_dd_pct) if dd else 0.0,
        },
        "kill_switch": {
            "active": bool(ks.active) if ks else False,
            "triggered_at": (ks.triggered_at.isoformat() if (ks and ks.triggered_at) else None),
            "reason": ks.reason if ks else None,
        },
        "limits": limits,
        "last_event": {
            "ts": last_event.ts.isoformat(),
            "kind": last_event.kind,
            "severity": last_event.severity,
            "message": last_event.message,
        } if last_event else None,
    }


async def _mode_state() -> dict[str, Any]:
    """Reads ONLY env settings (we don't await an async DB call here so the
    aggregator stays fast). The /mode endpoint surfaces the DB-override case
    separately."""
    settings = get_settings()
    return {
        "agent_mode": settings.agent_mode,
        "signal_mode": settings.signal_mode,
    }


async def _decision_breakdown(session: AsyncSession) -> dict[str, Any]:
    """Per-pair × per-outcome counts since midnight, hourly stack,
    and (new) per-reason reject breakdown + near-miss list.

    Reject reasons live in `decision_steps.outputs.risk_reason` for the
    Risk agent step — we join Decisions back to that to surface the
    *why* alongside the *what*.
    """
    midnight = datetime.now(tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    rows = (
        await session.execute(
            select(Decision.pair, Decision.outcome, func.count(Decision.id))
            .where(Decision.ts >= midnight)
            .group_by(Decision.pair, Decision.outcome)
        )
    ).all()
    by_pair: dict[str, dict[str, int]] = {}
    for pair, outcome, n in rows:
        slot = by_pair.setdefault(
            pair, {"OPEN": 0, "CLOSE": 0, "HOLD": 0, "REJECT": 0}
        )
        slot[outcome] = int(n)

    # Hour buckets
    hour_rows = (
        await session.execute(
            select(
                func.date_trunc("hour", Decision.ts).label("hour"),
                Decision.outcome,
                func.count(Decision.id),
            )
            .where(Decision.ts >= midnight)
            .group_by("hour", Decision.outcome)
            .order_by("hour")
        )
    ).all()
    by_hour: dict[str, dict[str, int]] = {}
    for hour, outcome, n in hour_rows:
        slot = by_hour.setdefault(
            hour.isoformat(), {"OPEN": 0, "CLOSE": 0, "HOLD": 0, "REJECT": 0}
        )
        slot[outcome] = int(n)

    # ---------- NEW: per-reason reject breakdown (today) ----------
    reason_rows = (
        await session.execute(
            select(
                DecisionStep.outputs["risk_reason"].astext.label("reason"),
                Decision.pair,
                func.count(Decision.id),
            )
            .join(Decision, Decision.id == DecisionStep.decision_id)
            .where(
                Decision.ts >= midnight,
                Decision.outcome == "REJECT",
                DecisionStep.agent == "risk",
                DecisionStep.outputs["risk_reason"].astext.is_not(None),
            )
            .group_by("reason", Decision.pair)
        )
    ).all()
    by_reason_total: dict[str, int] = {}
    by_reason_by_pair: dict[str, dict[str, int]] = {}
    for reason, pair, n in reason_rows:
        if reason in (None, "ok"):
            continue
        by_reason_total[reason] = by_reason_total.get(reason, 0) + int(n)
        by_reason_by_pair.setdefault(reason, {})[pair] = int(n)

    # ---------- NEW: near-misses (confidence 0.45 - 0.55, REJECTed for low_conf) ----------
    near_miss_rows = (
        await session.execute(
            select(
                Decision.id, Decision.ts, Decision.pair, Decision.confidence
            )
            .where(
                Decision.ts >= midnight,
                Decision.outcome == "REJECT",
                Decision.confidence.between(0.45, 0.549),
            )
            .order_by(Decision.confidence.desc())
            .limit(20)
        )
    ).all()
    near_misses = [
        {
            "id": r[0],
            "ts": r[1].isoformat(),
            "pair": r[2],
            "confidence": float(r[3]) if r[3] is not None else None,
        }
        for r in near_miss_rows
    ]

    return {
        "by_pair": by_pair,
        "by_hour": by_hour,
        "by_reason": by_reason_total,
        "by_reason_by_pair": by_reason_by_pair,
        "near_misses": near_misses,
    }


async def _equity_curve(session: AsyncSession, points: int = 200) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(EquityPoint).order_by(desc(EquityPoint.ts)).limit(points)
        )
    ).scalars().all()
    return [
        {
            "ts": r.ts.isoformat(),
            "equity_gbp": float(r.equity_gbp),
            "cash_gbp": float(r.cash_gbp),
            "open_pnl_gbp": float(r.open_pnl_gbp),
            "drawdown_pct": float(r.drawdown_pct),
        }
        for r in reversed(rows)
    ]


async def _active_models(session: AsyncSession) -> dict[str, dict[str, Any]]:
    rows = (
        await session.execute(
            select(ModelArtifact)
            .where(ModelArtifact.is_active.is_(True))
            .order_by(desc(ModelArtifact.trained_at))
        )
    ).scalars().all()
    by_pair: dict[str, dict[str, Any]] = {}
    for m in rows:
        by_pair.setdefault(m.pair, {
            "name": m.name, "version": m.version, "kind": m.kind,
            "val_auc": float(m.val_auc) if m.val_auc is not None else None,
            "val_brier": float(m.val_brier) if m.val_brier is not None else None,
            "trained_at": m.trained_at.isoformat(),
        })
    return by_pair


def _overnight_summary() -> dict[str, Any] | None:
    """Best-effort: load the latest overnight report from disk."""
    try:
        from ...health.overnight import load_latest_report
        rep = load_latest_report()
    except Exception:
        return None
    if rep is None:
        return None
    counts = {"ok": 0, "info": 0, "warning": 0, "critical": 0}
    for c in rep.get("checks", []):
        sev = c.get("severity", "ok")
        counts[sev] = counts.get(sev, 0) + 1
    return {
        "overall": rep.get("overall"),
        "summary": rep.get("summary"),
        "finished_at": rep.get("finished_at"),
        "duration_s": rep.get("duration_s"),
        "check_counts": counts,
    }


@router.get("")
async def get_dashboard(session: SessionDep) -> dict[str, Any]:
    """Aggregated dashboard payload."""
    return {
        "ts": datetime.now(tz=timezone.utc).isoformat(),
        "kpi": {
            "equity": await _kpi_equity(session),
            "positions": await _kpi_positions(session),
            "decisions_today": await _kpi_decisions_today(session),
            "heartbeat": await _kpi_heartbeat(session),
        },
        "signals": await _signal_grid(session),
        "positions": await _open_positions(session),
        "risk": await _risk_state(session),
        "mode": await _mode_state(),
        "decisions_breakdown": await _decision_breakdown(session),
        "equity_curve": await _equity_curve(session, points=200),
        "active_models": await _active_models(session),
        "overnight": _overnight_summary(),
    }
