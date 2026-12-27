"""Alembic migration environment strictly scoped to FastAPI-owned tables (`OwnedBase`)."""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from public_api.models.base import OwnedBase
from public_api.models import owned as _owned  # noqa: F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Only FastAPI-owned operational tables are tracked by Alembic.
# Django-owned tables live on SharedBase and are ignored completely.
target_metadata = OwnedBase.metadata

db_url = os.getenv(
    "FASTAPI_MIGRATION_DATABASE_URL",
    os.getenv(
        "MIGRATION_DATABASE_URL",
        "postgresql://teamflow_admin:local-dev-admin-password-change-me@localhost:5432/teamflow",
    ),
)
# Normalize psycopg3/asyncpg URLs for synchronous Alembic migrations
if db_url.startswith("postgresql+asyncpg://"):
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://", 1)
if db_url.startswith("postgresql://"):
    db_url = db_url.replace("postgresql://", "postgresql+psycopg://", 1)

config.set_main_option("sqlalchemy.url", db_url)


def run_migrations_offline() -> None:
    context.configure(
        url=db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table="alembic_version_fastapi",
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
            version_table="alembic_version_fastapi",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
