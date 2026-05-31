"""FastAPI application entrypoint.

Lifespan:
  - startup: configure logging, init DB engine
  - shutdown: dispose engine

Mounts /metrics for Prometheus, all routers under /api/v1.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from ..config import get_settings
from ..db.engine import dispose_engine, init_engine
from ..logging_setup import configure_logging, get_logger
from ..metrics import render
from .middleware import RequestIdMiddleware
from .routers import (
    alerts,
    backtest,
    dashboard,
    decisions,
    health,
    mode,
    pairs,
    positions,
    prices,
    research,
    risk,
    signals,
)

_log = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    init_engine()
    _log.info("api.starting", env=get_settings().app_env)
    yield
    await dispose_engine()
    _log.info("api.stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title="fx-agent API",
        version="0.1.0",
        description="Event-driven FX paper-trading agent",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=True,
    )
    app.add_middleware(RequestIdMiddleware)

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint() -> PlainTextResponse:
        body, ctype = render()
        return PlainTextResponse(content=body, media_type=ctype)

    app.include_router(health.router)
    api_v1 = "/api/v1"
    app.include_router(pairs.router, prefix=api_v1)
    app.include_router(prices.router, prefix=api_v1)
    app.include_router(signals.router, prefix=api_v1)
    app.include_router(decisions.router, prefix=api_v1)
    app.include_router(positions.router, prefix=api_v1)
    app.include_router(risk.router, prefix=api_v1)
    app.include_router(mode.router, prefix=api_v1)
    app.include_router(research.router, prefix=api_v1)
    app.include_router(alerts.router, prefix=api_v1)
    app.include_router(backtest.router, prefix=api_v1)
    app.include_router(dashboard.router, prefix=api_v1)
    return app


app = create_app()
