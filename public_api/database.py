"""SQLAlchemy 2 async engine and tenant-scoped RLS session helper.

Note for PgBouncer transaction pooling:
`statement_cache_size=0` disables asyncpg prepared statement caching so pooled backend
connections can be safely multiplexed across client transactions.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from public_api.config import get_settings

_settings = get_settings()

engine: AsyncEngine = create_async_engine(
    _settings.fastapi_database_url,
    pool_size=_settings.fastapi_db_pool_size,
    max_overflow=_settings.fastapi_db_max_overflow,
    pool_pre_ping=True,
    connect_args={
        "statement_cache_size": 0,
        "prepared_statement_cache_size": 0,
        "prepared_statement_name_func": lambda: f"__asyncpg_{uuid.uuid4()}__",
    },
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


@asynccontextmanager
async def tenant_transaction(
    session: AsyncSession,
    tenant_id: str | uuid.UUID,
) -> AsyncGenerator[AsyncSession, None]:
    """Start a transaction and set transaction-local `app.tenant_id` for PostgreSQL RLS."""
    tid = str(uuid.UUID(str(tenant_id)))
    async with session.begin():
        await session.execute(
            text("SELECT set_config('app.tenant_id', :tid, true)"),
            {"tid": tid},
        )
        yield session
