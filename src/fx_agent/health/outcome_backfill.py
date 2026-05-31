"""Resolve realised outcomes for past predictions (Q2 Tier 1).

For every Prediction row that's old enough to know "did the next day go up
or down", we write a `prediction_outcomes` row. Designed to run nightly.

Outcome resolution rule:
  - look at PriceBar entries for the pair on `prediction_ts` and the next
    trading day (granularity='D')
  - compute realised next-day log-return
  - direction = sign(realised_return)
  - correct = (prob_up > 0.5 and direction > 0) or (prob_up < 0.5 and direction < 0)

We bucket confidence into 0.05-wide intervals so the table can produce
per-bucket hit rates without further math.
"""

from __future__ import annotations

import math
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import desc, select

from ..db.engine import get_session
from ..db.models import PredictionOutcome, Prediction, PriceBar
from ..logging_setup import get_logger

_log = get_logger(__name__)


def _bucket(conf: float) -> float:
    """0.18 -> 0.15; 0.62 -> 0.60; 0.99 -> 0.95."""
    if conf < 0 or conf > 1 or math.isnan(conf):
        return 0.0
    return round(math.floor(conf * 20) / 20, 2)


async def resolve_recent(
    *,
    max_age_days: int = 30,
    min_age_days: int = 1,
) -> dict[str, int]:
    """Walk through predictions older than `min_age_days` and write outcomes.

    Idempotent: predictions that already have an outcome are skipped via the
    unique constraint.
    """
    now = datetime.now(tz=timezone.utc)
    cutoff_new = now - timedelta(days=min_age_days)
    cutoff_old = now - timedelta(days=max_age_days)

    resolved = 0
    skipped = 0
    no_bar = 0
    started = time.monotonic()

    async with get_session() as session:
        already = await session.execute(
            select(PredictionOutcome.prediction_id)
            .where(PredictionOutcome.resolved_at >= cutoff_old)
        )
        already_ids = {row[0] for row in already.all()}

        preds = (
            await session.execute(
                select(Prediction)
                .where(
                    Prediction.ts >= cutoff_old,
                    Prediction.ts <= cutoff_new,
                )
                .order_by(Prediction.ts.asc())
            )
        ).scalars().all()

        for p in preds:
            if p.id in already_ids:
                skipped += 1
                continue
            # Need the daily bar on prediction date and the next daily bar.
            bars = (
                await session.execute(
                    select(PriceBar)
                    .where(
                        PriceBar.pair == p.pair,
                        PriceBar.granularity == "D",
                        PriceBar.ts >= p.ts - timedelta(days=2),
                        PriceBar.ts <= p.ts + timedelta(days=3),
                    )
                    .order_by(PriceBar.ts.asc())
                )
            ).scalars().all()
            if len(bars) < 2:
                no_bar += 1
                continue
            # Find bar at or before p.ts and the next bar.
            base = None
            nxt = None
            for i, b in enumerate(bars):
                if b.ts <= p.ts:
                    base = b
                else:
                    nxt = b
                    break
            if base is None or nxt is None or base.close <= 0:
                no_bar += 1
                continue
            realised = math.log(nxt.close / base.close)
            direction = 1 if realised > 0 else -1 if realised < 0 else 0
            correct = (p.prob_up > 0.5 and direction > 0) or (
                p.prob_up < 0.5 and direction < 0
            )
            session.add(
                PredictionOutcome(
                    prediction_id=p.id,
                    pair=p.pair,
                    prediction_ts=p.ts,
                    prob_up=float(p.prob_up),
                    confidence=float(p.confidence),
                    realised_return=float(realised),
                    realised_direction=direction,
                    correct=bool(correct),
                    confidence_bucket=_bucket(float(p.confidence)),
                    resolved_at=now,
                )
            )
            resolved += 1
        await session.commit()

    elapsed = time.monotonic() - started
    _log.info(
        "outcome_backfill.done",
        resolved=resolved, skipped=skipped, no_bar=no_bar,
        elapsed_s=round(elapsed, 2),
    )
    return {
        "resolved": resolved,
        "skipped": skipped,
        "no_bar": no_bar,
    }
