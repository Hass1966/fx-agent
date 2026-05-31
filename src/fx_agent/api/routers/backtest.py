"""Backtest API — run strategies on demand, return JSON metrics + equity curves.

Used by the frontend `Backtest` page. Runs are fast (<1s for the 7-pair
2-year panel) so we serve them synchronously; if panels grow, switch to
a background job pattern (Prefect or asyncio task).
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException

from ...backtest import (
    compare_strategies,
    run_ai_overlay_all_pairs,
    run_backtest_all_pairs,
)
from ...strategy import (
    BaselineCombiner,
    CarryStrategy,
    TrendStrategy,
    ValueStrategy,
)

router = APIRouter(prefix="/backtest", tags=["backtest"])

KnownStrategy = Literal["carry", "trend", "baseline", "baseline+ai", "baseline+ai_static", "all", "all+ai"]


def _build_strategy(name: str):
    n = name.lower()
    if n == "carry":
        return CarryStrategy()
    if n == "trend":
        return TrendStrategy()
    if n in {"baseline", "carry+trend"}:
        return BaselineCombiner([CarryStrategy(), TrendStrategy(), ValueStrategy()])
    raise HTTPException(400, f"unknown strategy {name!r}; use /backtest/run with strategy=baseline+ai for AI overlay")


def _curve_to_payload(curve, max_points: int = 600) -> list[dict]:
    if curve is None or curve.empty:
        return []
    # Sub-sample if the curve is large so the frontend payload stays light
    step = max(1, len(curve) // max_points)
    sub = curve.iloc[::step]
    equity = (1.0 + sub["net_ret"]).cumprod()
    return [
        {
            "ts": ts.isoformat() if hasattr(ts, "isoformat") else str(ts),
            "equity": float(equity.iloc[i]),
            "net_ret": float(sub["net_ret"].iloc[i]),
            "position": float(sub.get("position", 0.0).iloc[i]) if "position" in sub.columns else 0.0,
        }
        for i, ts in enumerate(sub.index)
    ]


@router.get("/run")
async def run(strategy: str = "all", pair: str | None = None) -> dict:
    """Run a walk-forward backtest.

    `strategy` ∈ {"carry", "trend", "baseline", "baseline+ai",
                  "baseline+ai_static", "all", "all+ai"}.

    `all+ai` includes the walk-forward retrained AI overlay alongside
    the three no-AI baselines — this is the canonical 4-way comparison.
    `baseline+ai_static` uses the single trained ensemble (in-sample
    bias warning — sanity check only, do not report).
    """
    pairs = [pair] if pair else None
    s_lower = strategy.lower()
    results: dict = {}

    if s_lower in {"all", "all+ai"}:
        strats = [
            CarryStrategy(),
            TrendStrategy(),
            BaselineCombiner([CarryStrategy(), TrendStrategy(), ValueStrategy()]),
        ]
        results = await compare_strategies(strats, pairs=pairs)
        if s_lower == "all+ai":
            ai = await run_ai_overlay_all_pairs(pairs=pairs, use_walkforward=True)
            results[ai.strategy_name] = ai
    elif s_lower == "baseline+ai":
        ai = await run_ai_overlay_all_pairs(pairs=pairs, use_walkforward=True)
        results[ai.strategy_name] = ai
    elif s_lower == "baseline+ai_static":
        ai = await run_ai_overlay_all_pairs(
            pairs=pairs, use_walkforward=False, name="baseline+ai_static",
        )
        results[ai.strategy_name] = ai
    else:
        s = _build_strategy(strategy)
        results = {s.name: await run_backtest_all_pairs(s, pairs=pairs)}

    payload: dict[str, dict] = {}
    for name, res in results.items():
        payload[name] = {
            "aggregate": res.aggregate_metrics.as_dict() if res.aggregate_metrics else {},
            "by_pair": {p: m.as_dict() for p, m in res.by_pair_metrics.items()},
            "aggregate_curve": _curve_to_payload(res.aggregate_curve),
            "by_pair_curves": {
                p: _curve_to_payload(c) for p, c in res.by_pair_curves.items()
            },
        }
    return {"strategies": payload}
