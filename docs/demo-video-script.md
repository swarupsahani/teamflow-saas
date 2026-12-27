# TeamFlow SaaS — 10-Minute Demo Video Script

| Timestamp | Segment | What to Show |
| --- | --- | --- |
| 0:00 – 1:00 | **Problem & Architecture** | Open `README.md` Mermaid diagram. Explain Django (identity/control plane) vs FastAPI (high-throughput public API) sharing PostgreSQL 16 with PgBouncer & forced RLS. |
| 1:00 – 2:15 | **One-Command Stack** | Show `docker compose ps` (all services healthy), open `https://localhost:8443/api/docs/` and `/api/v1/docs`, show `scripts/seed_demo_tenants.py` output with KIIT & Odisha tenants. |
| 2:15 – 4:00 | **Auth, JWKS & OAuth2** | Run Bruno `Login` (RS256 JWT), inspect `/api/auth/jwks/`, run `rotate_signing_key` showing zero-downtime grace window, then exchange OAuth2 `client_credentials` at `/api/v1/oauth/token`. |
| 4:00 – 5:30 | **RLS & Cross-Tenant Isolation** | Run `pytest tests/security/test_cross_tenant_isolation_and_rls.py` showing API 404 isolation **and** raw SQL `teamflow_app` role blocked by PostgreSQL RLS (`0 rows`, `InsufficientPrivilege` on spoofed insert). |
| 5:30 – 6:45 | **Public API v1 Features** | Demonstrate idempotency key (`400` missing, `201` create, replay same response, `409` changed payload), keyset cursor pagination, filtering, allow-listed sorting, and `429 Retry-After` rate limiting. |
| 6:45 – 7:45 | **Real-Time WS, Cache & Celery** | Connect WebSocket client to `/ws/workspace/`, create a task and show live broadcast. Hit `/api/dashboard/stats/` showing `X-Cache: MISS` -> `HIT` -> post-commit invalidation. Show Celery logs for chord aggregation and SSRF-blocked webhook. |
| 7:45 – 9:00 | **Observability & Performance** | Open Jaeger trace spanning Django -> DB -> Celery worker with matching `trace_id` in `structlog` JSON logs. Open Grafana dashboard (`teamflow-overview.json`) and summarize Locust p95 results + flame graph. |
| 9:00 – 10:00 | **CI & Security Wrap-Up** | Show green GitHub Actions workflow (`ruff`, `mypy`, `pytest >=80%`, `pip-audit`, Trivy), summarize OWASP API Top 10 threat model, and close. |
