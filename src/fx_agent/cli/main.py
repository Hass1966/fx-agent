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
app.add_typer(agent_app, name="agent")
app.add_typer(rag_app, name="rag")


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
