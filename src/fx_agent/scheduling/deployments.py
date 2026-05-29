"""Prefect deployment definitions.

Run manually with:
    python -m fx_agent.scheduling.deployments

This registers serve-style deployments on the local Prefect ephemeral
server. Cron strings are conservative — adjust to taste.
"""

from __future__ import annotations

import asyncio

from prefect import serve

from .flows import (
    daily_ingest_flow,
    features_build_flow,
    rag_ingest_flow,
    train_all_flow,
)


def main() -> None:
    asyncio.run(
        serve(
            daily_ingest_flow.to_deployment(
                name="daily-ingest", cron="15 22 * * *", tags=["fx-agent"]
            ),
            rag_ingest_flow.to_deployment(
                name="rag-ingest", cron="0 6 * * *", tags=["fx-agent"]
            ),
            features_build_flow.to_deployment(
                name="features-build", cron="30 22 * * *", tags=["fx-agent"]
            ),
            train_all_flow.to_deployment(
                name="train-all", cron="0 23 * * 0", tags=["fx-agent"]
            ),
        )
    )


if __name__ == "__main__":
    main()
