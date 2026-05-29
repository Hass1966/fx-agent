"""Async SQLAlchemy engine + session factory.

We expose:
  - `init_engine()` — called once at app start (FastAPI lifespan).
  - `get_session()` — async-context-manager session for ad-hoc use.
  - FastAPI DI uses `deps.session_dep` which wraps the same factory.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from ..config import get_settings
from ..logging_setup import get_logger

_log = get_logger(__name__)

_engine: AsyncEngine | None = None
_SessionFactory: async_sessionmaker[AsyncSession] | None = None


def init_engine() -> AsyncEngine:
    """Construct and stash the engine. Idempotent."""
    global _engine, _SessionFactory  # noqa: PLW0603
    if _engine is not None:
        return _engine
    settings = get_settings()
    _engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
        echo=False,
        future=True,
    )
    _SessionFactory = async_sessionmaker(
        _engine,
        expire_on_commit=False,
        class_=AsyncSession,
        autoflush=False,
    )
    _log.info("db.engine.initialised", url=settings.database_url.split("@")[-1])
    return _engine


async def dispose_engine() -> None:
    global _engine, _SessionFactory  # noqa: PLW0603
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _SessionFactory = None


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield a session, rolling back on error."""
    if _SessionFactory is None:
        init_engine()
    assert _SessionFactory is not None
    async with _SessionFactory() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _SessionFactory is None:
        init_engine()
    assert _SessionFactory is not None
    return _SessionFactory
