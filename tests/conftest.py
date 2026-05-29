"""Pytest fixtures.

Most unit tests run without any external dependency. Integration tests
that need Postgres or Ollama are marked accordingly and skipped if the
backing service is unavailable.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Force a deterministic env for tests — overridden by individual tests if needed.
os.environ.setdefault("APP_ENV", "local")
os.environ.setdefault("LOG_FORMAT", "console")
os.environ.setdefault("OANDA_ENV", "practice")
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://fxagent:test@localhost:5435/fxagent")
os.environ.setdefault("DATABASE_URL_SYNC", "postgresql+psycopg://fxagent:test@localhost:5435/fxagent")


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture
def fixtures_dir(repo_root: Path) -> Path:
    return repo_root / "tests" / "fixtures"
