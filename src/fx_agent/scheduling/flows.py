"""Prefect-wrapped flows.

`prefect deploy` (manual) or the in-process `serve` mode (started by
`fx-prefect.service`) picks these up and runs them on schedule.
"""

from __future__ import annotations

from prefect import flow, task

from ..constants import MAJOR_USD_PAIRS
from ..data.flows import (
    ingest_calendar,
    ingest_central_banks,
    ingest_cot,
    ingest_fred_macro,
    ingest_prices,
)
from ..features.pipeline import build_snapshots_for_pair
from ..ml.train import train_all
from ..rag.ingest import ingest_recent_statements


@task
async def _t_prices() -> int:
    return await ingest_prices()


@task
async def _t_fred() -> int:
    return await ingest_fred_macro()


@task
async def _t_cot() -> int:
    return await ingest_cot()


@task
async def _t_calendar() -> int:
    return await ingest_calendar()


@task
async def _t_cb() -> int:
    return await ingest_central_banks()


@task
async def _t_rag() -> dict[str, int]:
    return await ingest_recent_statements()


@task
async def _t_features(pair: str) -> int:
    return await build_snapshots_for_pair(pair)


@task
async def _t_train() -> dict[str, dict[str, float]]:
    return await train_all()


@flow(name="fx-daily-ingest")
async def daily_ingest_flow() -> dict[str, int]:
    return {
        "prices": await _t_prices(),
        "fred": await _t_fred(),
        "cot": await _t_cot(),
        "calendar": await _t_calendar(),
        "cb": await _t_cb(),
    }


@flow(name="fx-rag-ingest")
async def rag_ingest_flow() -> dict[str, int]:
    return await _t_rag()


@flow(name="fx-features-build")
async def features_build_flow() -> dict[str, int]:
    out: dict[str, int] = {}
    for pair in MAJOR_USD_PAIRS:
        out[pair] = await _t_features(pair)
    return out


@flow(name="fx-train-all")
async def train_all_flow() -> dict[str, dict[str, float]]:
    return await _t_train()
