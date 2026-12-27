# TeamFlow SaaS — Architecture

## 1. Layered Design

Both services enforce strict separation of concerns so business logic never lives in views or routers:

```text
Router / DRF View
    └── Service Layer (transactions, RLS context, cache invalidation, audit, events)
            └── Repository Layer (parameterized queries, eager loading, keyset pagination)
                    └── Django ORM / SQLAlchemy 2 Async
                            └── PgBouncer (transaction mode)
                                    └── PostgreSQL 16 (forced RLS)
```

## 2. Migration Ownership Boundary

| Tool | Version Table | Tables Owned |
| --- | --- | --- |
| **Django Migrations** | `django_migrations` | `tenants`, `users`, `signing_keys`, `refresh_tokens`, `roles`, `memberships`, `invitations`, `oauth_clients`, `projects`, `tasks`, `comments`, `billing_accounts`, `usage_records`, `notifications`, `audit_logs`, `webhook_endpoints`, `webhook_deliveries` |
| **Alembic** | `alembic_version_fastapi` | `api_idempotency_records`, `api_request_logs` |

In `public_api/models/`:
- `SharedBase` maps Django-owned tables read/write for FastAPI without Alembic ever managing them.
- `OwnedBase` holds FastAPI-owned operational tables and is the **only** metadata passed to Alembic's `target_metadata`.

## 3. Distributed Trace Propagation

When a client creates a project or task in Django:
1. `RequestObservabilityMiddleware` generates/propagates `X-Request-ID` and OpenTelemetry creates the root HTTP span.
2. `structlog` injects `trace_id` and `span_id` into every JSON log line (with sensitive field redaction).
3. `PsycopgInstrumentor` / `SQLAlchemyInstrumentor` / `AsyncPGInstrumentor` create DB child spans.
4. `CeleryInstrumentor` injects W3C `traceparent` headers into Redis broker messages so worker tasks (`send_invitation_email`, `deliver_webhook`, `aggregate_tenant_usage`) continue the **exact same trace ID**.

## 4. Background Queue Separation

- **`default` queue**: latency-sensitive tasks (welcome email, invitation email, Beat cleanups).
- **`slow` queue**: heavy or external-network tasks (nightly usage aggregation chord, outbound webhook deliveries with retries/backoff).
