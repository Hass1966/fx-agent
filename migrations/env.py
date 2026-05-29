"""Alembic environment.

Reads DB URL from `fx_agent.config.get_settings().database_url_sync` so
the same .env that drives the app drives migrations. We use the *sync*
URL here because Alembic itself runs synchronously.
"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, engine_from_config, pool, text

from fx_agent.config import get_settings
from fx_agent.db.base import Base
from fx_agent.db import models  # noqa: F401  — registers all model classes

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url_sync)

target_metadata = Base.metadata


def _ensure_mlflow_database() -> None:
    """Create the `mlflow` database if missing.

    CREATE DATABASE cannot run inside a transaction block, so we do it
    here via a dedicated AUTOCOMMIT connection before the Alembic
    migrations begin their own transaction.
    """
    main_url = settings.database_url_sync
    # connect to the `postgres` admin DB so we can CREATE DATABASE
    if "/" in main_url:
        admin_url, _ = main_url.rsplit("/", 1)
        admin_url = f"{admin_url}/postgres"
    else:
        admin_url = main_url
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = 'mlflow'")
            ).first()
            if exists is None:
                conn.execute(text("CREATE DATABASE mlflow"))
    finally:
        engine.dispose()


_ensure_mlflow_database()


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
