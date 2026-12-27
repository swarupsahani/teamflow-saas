"""PostgreSQL Row-Level Security (RLS) helpers and transaction-local context management.

Every tenant-scoped table enforces:
    USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)

The application DB role (`teamflow_app`) is NEVER table owner and has NOBYPASSRLS.
`set_config('app.tenant_id', :tid, true)` is transaction-local so it resets automatically
at COMMIT/ROLLBACK — completely safe with PgBouncer transaction pooling.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar

from django.db import connection, transaction

_current_tenant_id: ContextVar[str | None] = ContextVar("current_tenant_id", default=None)

TENANT_SCOPED_TABLES: tuple[str, ...] = (
    "roles",
    "memberships",
    "invitations",
    "oauth_clients",
    "projects",
    "tasks",
    "comments",
    "billing_accounts",
    "usage_records",
    "notifications",
    "audit_logs",
    "webhook_endpoints",
    "webhook_deliveries",
)


def get_current_tenant_id() -> str | None:
    return _current_tenant_id.get()


def set_current_tenant_id(tenant_id: str | uuid.UUID | None) -> None:
    _current_tenant_id.set(str(tenant_id) if tenant_id is not None else None)


def _is_postgres() -> bool:
    return connection.vendor == "postgresql"


def set_tenant_context(tenant_id: str | uuid.UUID) -> None:
    """Apply transaction-local app.tenant_id on the active PostgreSQL connection."""
    tid = str(uuid.UUID(str(tenant_id)))
    set_current_tenant_id(tid)
    if _is_postgres():
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [tid])


def clear_tenant_context() -> None:
    """Clear transaction-local app.tenant_id."""
    set_current_tenant_id(None)
    if _is_postgres():
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.tenant_id', '', true)")


@contextmanager
def tenant_db_context(tenant_id: str | uuid.UUID) -> Generator[str, None, None]:
    """Open an atomic transaction scoped to `tenant_id` via PostgreSQL RLS."""
    previous = get_current_tenant_id()
    tid = str(uuid.UUID(str(tenant_id)))
    with transaction.atomic():
        set_tenant_context(tid)
        try:
            yield tid
        finally:
            set_current_tenant_id(previous)


def build_rls_sql(table_name: str, app_role: str = "teamflow_app") -> str:
    """Return idempotent DDL enabling & forcing tenant-isolation RLS on `table_name`."""
    policy_name = f"{table_name}_tenant_isolation"
    return f"""
ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table_name} FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS {policy_name} ON {table_name};
CREATE POLICY {policy_name} ON {table_name}
    FOR ALL
    TO {app_role}
    USING (
        tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    )
    WITH CHECK (
        tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    );
""".strip()


def build_drop_rls_sql(table_name: str) -> str:
    policy_name = f"{table_name}_tenant_isolation"
    return f"""
DROP POLICY IF EXISTS {policy_name} ON {table_name};
ALTER TABLE {table_name} NO FORCE ROW LEVEL SECURITY;
ALTER TABLE {table_name} DISABLE ROW LEVEL SECURITY;
""".strip()
