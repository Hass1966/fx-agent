"""Typer CLI: one place to launch every off-band job.

  fx ingest [--all|--prices|--fred|--cot|--calendar|--cb]
  fx features --build
  fx rag ingest
  fx train --all
  fx agent run
  fx stream
  fx verify
"""

from __future__ import annotations

import asyncio

import typer
from rich import print as rprint

from ..constants import MAJOR_USD_PAIRS
from ..data.flows import (
    ingest_all,
    ingest_calendar,
    ingest_central_banks,
    ingest_cot,
    ingest_fred_macro,
    ingest_prices,
)
from ..features.pipeline import build_snapshots_for_pair
from ..logging_setup import configure_logging, get_logger
from ..ml.train import train_all, train_pair
from ..rag.ingest import ingest_recent_statements

app = typer.Typer(help="fx-agent CLI")
agent_app = typer.Typer(help="agent loop")
rag_app = typer.Typer(help="rag ops")
backtest_app = typer.Typer(help="walk-forward backtests")
health_app = typer.Typer(help="health & diagnostic checks")
app.add_typer(agent_app, name="agent")
app.add_typer(rag_app, name="rag")
app.add_typer(backtest_app, name="backtest")
app.add_typer(health_app, name="health")


# ---------- health ----------
@health_app.command("outcomes")
def health_outcomes(
    min_age_days: int = typer.Option(1, help="minimum age before a prediction is resolvable"),
    max_age_days: int = typer.Option(30, help="don't look further back than this"),
) -> None:
    """Backfill prediction_outcomes from the predictions table.

    Idempotent. Runs nightly via cron. Accumulated outcomes feed the
    Q2 Tier 2 per-pair threshold adapter (later) and a live-ECE drift gauge.
    """
    configure_logging()
    from ..health.outcome_backfill import resolve_recent
    async def _go():
        out = await resolve_recent(min_age_days=min_age_days, max_age_days=max_age_days)
        rprint(out)
    asyncio.run(_go())


@health_app.command("overnight")
def health_overnight(
    trip_on_disconnect: bool = typer.Option(False, help="trip kill switch if broker is disconnected"),
    no_alert: bool = typer.Option(False, help="skip alert dispatcher even on warn/critical"),
) -> None:
    """Run the overnight health check + emit the JSON report."""
    configure_logging()
    from ..health.overnight import run_overnight_check

    async def _go():
        r = await run_overnight_check(
            alert_on_critical=not no_alert,
            trip_kill_switch_on_broker_disconnect=trip_on_disconnect,
        )
        rprint(f"[bold cyan]{r.summary}[/bold cyan]  ({r.duration_s:.1f}s)")
        for c in r.checks:
            color = {"ok": "green", "info": "blue", "warning": "yellow", "critical": "red"}[c.severity]
            rprint(f"  [{color}]{c.severity.upper():9s}[/{color}] {c.name:22s} {c.message}")

    asyncio.run(_go())


# ---------- ingest ----------
@app.command()
def ingest(
    all_: bool = typer.Option(True, "--all/--none"),
    prices_only: bool = typer.Option(False, "--prices"),
    fred_only: bool = typer.Option(False, "--fred"),
    cot_only: bool = typer.Option(False, "--cot"),
    cal_only: bool = typer.Option(False, "--calendar"),
    cb_only: bool = typer.Option(False, "--cb"),
) -> None:
    """Run one ingestion pass."""
    configure_logging()
    if prices_only:
        rprint(asyncio.run(ingest_prices()))
    elif fred_only:
        rprint(asyncio.run(ingest_fred_macro()))
    elif cot_only:
        rprint(asyncio.run(ingest_cot()))
    elif cal_only:
        rprint(asyncio.run(ingest_calendar()))
    elif cb_only:
        rprint(asyncio.run(ingest_central_banks()))
    else:
        rprint(asyncio.run(ingest_all()))


# ---------- features ----------
@app.command()
def features(
    build: bool = typer.Option(False, "--build"),
    pair: str | None = typer.Option(None, "--pair"),
) -> None:
    """Build feature snapshots."""
    configure_logging()
    pairs = [pair] if pair else list(MAJOR_USD_PAIRS)

    async def _run() -> dict[str, int]:
        return {p: await build_snapshots_for_pair(p) for p in pairs}

    rprint(asyncio.run(_run()))


# ---------- rag ----------
@rag_app.command("ingest")
def rag_ingest_cmd(limit: int = 50, no_extract: bool = False) -> None:
    configure_logging()
    rprint(asyncio.run(ingest_recent_statements(limit=limit, do_extract=not no_extract)))


# ---------- ml ----------
@app.command()
def train(
    all_: bool = typer.Option(True, "--all/--no-all"),
    pair: str | None = typer.Option(None, "--pair"),
) -> None:
    configure_logging()
    if pair:
        rprint(asyncio.run(train_pair(pair)))
    else:
        rprint(asyncio.run(train_all()))


# ---------- agent ----------
@agent_app.command("run")
def agent_run() -> None:
    configure_logging()
    from ..agents.loop import run_forever
    asyncio.run(run_forever())


@agent_app.command("tick")
def agent_tick() -> None:
    """Run exactly one tick of the orchestrator — useful for ops."""
    configure_logging()
    from ..agents.loop import run_loop_once
    rprint(asyncio.run(run_loop_once()))


# ---------- backtest ----------
@backtest_app.command("run")
def backtest_run(
    strategy: str = typer.Option(
        "baseline",
        help="carry | trend | baseline | baseline+ai | baseline+ai_static | all | all+ai",
    ),
    pair: str | None = typer.Option(None, help="single pair or 'all'"),
    save: bool = typer.Option(False, help="persist by-pair curves to data/backtests/"),
) -> None:
    """Walk-forward backtest. Honest, net of spread + swap costs.

    `all+ai` runs the canonical 4-way comparison: carry, trend, baseline
    (no-AI benchmark) + baseline+ai (walk-forward retrained — no leakage).
    `baseline+ai_static` reuses the single-fit ensemble (in-sample bias).
    """
    configure_logging()
    from pathlib import Path

    from ..backtest import (
        compare_strategies,
        run_ai_overlay_all_pairs,
        run_backtest_all_pairs,
    )
    from ..backtest.runner import format_report
    from ..strategy import (
        BaselineCombiner,
        CarryStrategy,
        TrendStrategy,
        ValueStrategy,
    )

    def _build(name: str):
        n = name.lower()
        if n == "carry":
            return CarryStrategy()
        if n == "trend":
            return TrendStrategy()
        if n in {"baseline", "carry+trend"}:
            return BaselineCombiner([CarryStrategy(), TrendStrategy(), ValueStrategy()])
        raise typer.BadParameter(f"unknown strategy {name!r}")

    pairs = [pair] if (pair and pair != "all") else None
    s_lower = strategy.lower()

    async def _go():
        results: dict = {}
        if s_lower in {"all", "all+ai"}:
            strats = [
                CarryStrategy(),
                TrendStrategy(),
                BaselineCombiner([CarryStrategy(), TrendStrategy(), ValueStrategy()]),
            ]
            results = await compare_strategies(strats, pairs=pairs)
            if s_lower == "all+ai":
                rprint("[yellow]training walk-forward AI (this takes 1–3 min)…[/yellow]")
                ai = await run_ai_overlay_all_pairs(pairs=pairs, use_walkforward=True)
                results[ai.strategy_name] = ai
        elif s_lower == "baseline+ai":
            rprint("[yellow]training walk-forward AI (this takes 1–3 min)…[/yellow]")
            ai = await run_ai_overlay_all_pairs(pairs=pairs, use_walkforward=True)
            results[ai.strategy_name] = ai
        elif s_lower == "baseline+ai_static":
            ai = await run_ai_overlay_all_pairs(
                pairs=pairs, use_walkforward=False, name="baseline+ai_static",
            )
            results[ai.strategy_name] = ai
        else:
            s = _build(strategy)
            r = await run_backtest_all_pairs(s, pairs=pairs)
            results = {s.name: r}

        rprint("[bold cyan]\nWalk-forward report[/bold cyan]")
        print(format_report(results))

        if save:
            out_dir = Path("data/backtests")
            out_dir.mkdir(parents=True, exist_ok=True)
            for sn, res in results.items():
                if res.aggregate_curve is not None:
                    res.aggregate_curve.to_parquet(out_dir / f"{sn}_aggregate.parquet")
                for p, curve in res.by_pair_curves.items():
                    curve.to_parquet(out_dir / f"{sn}_{p}.parquet")
            rprint(f"[dim]curves written to {out_dir}/[/dim]")

    asyncio.run(_go())


# ---------- stream ----------
@app.command()
def stream() -> None:
    """OANDA price stream consumer (writes ticks to logs only — daily-bar agent uses REST candles)."""
    configure_logging()
    from ..constants import MAJOR_USD_PAIRS as _M
    from ..data.oanda.stream import OandaStream
    log = get_logger("fx.stream")

    async def _run() -> None:
        stream = OandaStream()
        try:
            async for tick in stream.stream_prices(list(_M)):
                log.info("stream.tick", **{k: tick.get(k) for k in ("instrument", "time", "type")})
        finally:
            await stream.aclose()

    asyncio.run(_run())


# ---------- verify ----------
@app.command()
def verify() -> None:
    """End-to-end smoke test."""
    configure_logging()
    from sqlalchemy import text

    from ..db.engine import init_engine

    async def _run() -> dict[str, str]:
        from ..db.engine import get_session
        init_engine()
        out: dict[str, str] = {}
        async with get_session() as session:
            await session.execute(text("SELECT 1"))
            out["db"] = "ok"
        try:
            from ..data.oanda.rest import OandaREST
            r = OandaREST()
            try:
                acc = await r.get_account_summary()
                out["oanda"] = f"ok balance={acc.balance}"
            finally:
                await r.aclose()
        except Exception as e:
            out["oanda"] = f"skip: {e}"
        try:
            from ..rag.embeddings import make_embedder
            e = make_embedder()
            out["embeddings"] = f"ok dim={e.dim}"
        except Exception as e:
            out["embeddings"] = f"fail: {e}"
        return out

    rprint(asyncio.run(_run()))


if __name__ == "__main__":
    app()
