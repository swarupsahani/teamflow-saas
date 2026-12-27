# ADR 001 — Shared-Schema Multi-Tenancy with PostgreSQL Row-Level Security

- **Status:** Accepted
- **Date:** 2026-12-27

## Context

TeamFlow SaaS stores data for multiple independent companies inside a single PostgreSQL 16 cluster. We must guarantee zero cross-tenant data leakage even if an application query omits a `WHERE tenant_id = ...` filter or a developer makes an ORM mistake.

## Decision

1. **Shared schema with `tenant_id` discriminator** on every tenant-owned table (`roles`, `memberships`, `invitations`, `oauth_clients`, `projects`, `tasks`, `comments`, `billing_accounts`, `usage_records`, `notifications`, `audit_logs`, `webhook_endpoints`, `webhook_deliveries`, `api_idempotency_records`, `api_request_logs`).
2. **Defense-in-depth with PostgreSQL RLS** (`ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`) on every tenant-owned table:
   ```sql
   USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
   WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
   ```
3. **Transaction-local tenant context** via `SELECT set_config('app.tenant_id', :tid, true)` executed inside every tenant transaction in Django (`tenant_db_context`), FastAPI (`tenant_transaction`), and Celery tasks. Because the third argument is `true`, PostgreSQL resets `app.tenant_id` automatically at `COMMIT`/`ROLLBACK` — making it safe with **PgBouncer transaction pooling**.
4. **Least-privilege role separation:**
   - `teamflow_admin`: runs migrations only (table owner).
   - `teamflow_app`: runtime role for Django, FastAPI, and Celery (`NOSUPERUSER`, `NOBYPASSRLS`, non-owner).
5. **Pre-tenant lookup:** `resolve_oauth_client(p_client_id)` is a narrowly scoped `SECURITY DEFINER` function allowing `/api/v1/oauth/token` to verify credentials before `app.tenant_id` is known, without disabling RLS on `oauth_clients`.

## Consequences

- **Positive:** High resource efficiency, simple schema migrations, database-enforced tenant isolation, PgBouncer-compatible.
- **Trade-off:** Every database access touching tenant tables must execute inside a tenant-scoped transaction; automated RLS tests verify this invariant continuously in CI.
