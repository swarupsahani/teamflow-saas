# TeamFlow SaaS

**Multi-Tenant Project Management SaaS API built with Django 5.2 LTS + DRF + Channels + FastAPI + PostgreSQL 16 (RLS) + PgBouncer + Redis + Celery 5 + OpenTelemetry.**

---

## Architecture Overview

```mermaid
flowchart TB
    Client["Client / Bruno / Locust"] --> Nginx["Nginx (TLS Termination :8443)"]
    Nginx -->|/api/* /admin/*| Web["Django 5.2 + DRF (Gunicorn + Uvicorn ASGI :8000)"]
    Nginx -->|/ws/workspace/| Web
    Nginx -->|/api/v1/*| API["FastAPI Public API v1 (Uvicorn :8001)"]

    Web --> PgBouncer["PgBouncer (transaction pool :6432)"]
    API --> PgBouncer
    PgBouncer --> PG["PostgreSQL 16 + Forced RLS"]

    Web --> Redis["Redis 7 (Cache / Channels / Broker / Rate Limit)"]
    API --> Redis
    Worker["Celery Worker (default queue)"] --> Redis
    WorkerSlow["Celery Worker (slow queue)"] --> Redis
    Beat["Celery Beat"] --> Redis
    Worker --> PgBouncer
    WorkerSlow --> PgBouncer

    Web -.->|OTLP gRPC| OTel["OTel Collector"]
    API -.->|OTLP gRPC| OTel
    Worker -.->|OTLP gRPC| OTel
    OTel --> Jaeger["Jaeger Traces (:16686)"]
    OTel --> Prom["Prometheus (:9090)"]
    Web -.->|/metrics/| Prom
    API -.->|/metrics| Prom
    Prom --> Grafana["Grafana (:3001)"]
```

## Service Ownership

| Service | Responsibility |
| --- | --- |
| **Django (`web`)** | Tenant signup, identity, Argon2 auth, RS256 JWKS, RBAC/invitations, billing/usage models, audit logs, Channels WebSockets, admin, dashboard cache |
| **FastAPI (`api`)** | High-throughput async Public API v1 (`/api/v1/projects`, `/tasks`, `/comments`), OAuth2 client-credentials token endpoint, idempotency keys, Redis per-tenant rate limiting |
| **PostgreSQL + RLS** | Shared-schema tenancy with `tenant_id` on all tenant tables and forced RLS using transaction-local `app.tenant_id` |
| **Alembic** | Owns **only** FastAPI operational tables (`api_idempotency_records`, `api_request_logs`) |
| **Celery (`worker`, `worker-slow`, `beat`)** | Email invitations, nightly chord-based usage aggregation, periodic Beat cleanups, SSRF-safe HMAC-signed webhook deliveries |

## Quick Start (One Command)

### 1. Prepare environment and local TLS certificate

```bash
cp .env.example .env
sh infrastructure/nginx/generate-certs.sh
```

### 2. Start the full stack

```bash
docker compose up --build -d
```

The `migrate` job runs automatically before services start:
1. Generates/applies Django migrations (`config.settings.dev`)
2. Applies Alembic migrations for FastAPI-owned tables (`alembic upgrade head`)
3. Applies restricted `teamflow_app` role grants, forced RLS policies, and `resolve_oauth_client` (`scripts/apply_rls.sql`)

> **First commit note:** After running `docker compose up` with Python 3.12 / Django 5.2, commit the generated `apps/*/migrations/0001_initial.py` files to Git so future deployments don't regenerate them.

### 3. Seed two demo tenants

```bash
docker compose --profile seed run --rm seed
```

Demo credentials (**local development only**):
| Tenant | Plan | Login Email | Password |
| --- | --- | --- | --- |
| KIIT Software Solutions | `pro` | `owner@kiit-demo.example` | `DemoPass123!` |
| Odisha Tech Solutions | `business` | `owner@odisha-demo.example` | `DemoPass123!` |

The seed output also prints freshly generated OAuth2 `client_id` / `client_secret` pairs for testing `/api/v1/oauth/token`.

### 4. Local URLs

| Service | URL |
| --- | --- |
| Django/DRF Swagger | `https://localhost:8443/api/docs/` |
| FastAPI OpenAPI Docs | `https://localhost:8443/api/v1/docs` |
| Django Admin | `https://localhost:8443/admin/` |
| JWKS Endpoint | `https://localhost:8443/api/auth/jwks/` |
| WebSocket Workspace | `wss://localhost:8443/ws/workspace/?token=<access_token>` |
| Jaeger Tracing UI | `http://localhost:16686` |
| Prometheus | `http://localhost:9090` |
| Grafana Dashboard | `http://localhost:3001` |

## Testing & Quality

```bash
# Lint & type-check
ruff check apps config public_api tests scripts
mypy apps config public_api

# Run test suite with >=80% coverage requirement
pytest --cov=apps --cov=public_api --cov-report=term-missing --cov-fail-under=80

# Export OpenAPI specs for both services
python scripts/export_openapi.py

# Run Locust load test (targets: cached reads p95 < 250ms, writes p95 < 600ms @ 200 users)
locust -f tests/performance/locustfile.py --host https://localhost:8443 \
    --users 200 --spawn-rate 20 --run-time 2m --headless --csv locust_stats

# Security checks
python manage.py check --deploy
pip-audit --strict
```

## Documentation

- [Architecture Overview](docs/architecture.md)
- [ADR 001 — Shared-Schema Tenancy & PostgreSQL RLS](docs/adr/001-tenancy.md)
- [ADR 002 — RS256 JWT, JWKS Rotation & OAuth2](docs/adr/002-authentication.md)
- [Threat Model (OWASP API Top 10:2023)](docs/threat-model.md)
- [Performance Report & Pool Sizing](docs/performance-report.md)
- [10-Minute Demo Video Script](docs/demo-video-script.md)
- [Bruno API Collection](bruno/)

## Submission Status Checklist

- [x] Full source repository (Django + DRF + Channels + FastAPI + Alembic + Celery)
- [x] Generated Django 5.2 LTS migrations & Alembic migrations committed
- [x] PostgreSQL RLS bootstrap SQL (`scripts/apply_rls.sql`) with `SECURITY DEFINER` pre-tenant auth lookups
- [x] Docker Compose stack verified live (PostgreSQL 16, PgBouncer, Redis 7, Django, FastAPI, Celery workers/beat, Nginx TLS)
- [x] Live end-to-end checks passed (10/10 including cache MISS→HIT, idempotency 400/201/replay/409, OAuth2 scopes, cross-tenant 404, raw SQL RLS)
- [x] `python manage.py check --deploy` passed (0 security warnings)
- [x] OpenAPI specs exported (`docs/openapi/django-internal-api.json`, `docs/openapi/fastapi-public-api-v1.json`)
- [x] Observability configs (OTel Collector, Prometheus, Jaeger, Grafana dashboard JSON)
- [x] GitHub Actions CI workflow (ruff, mypy, pytest, pip-audit, Docker build, Trivy)
- [x] Test suite (unit, integration, cross-tenant isolation, raw SQL RLS, WS, Celery, Locust) & Bruno API collection
- [x] Architecture docs, ADRs, OWASP threat model, performance report template, demo script
- [ ] Start observability profile (`otel-collector`, `jaeger`, `prometheus`, `grafana`), run Locust load test & capture flame graph + trace screenshot
- [ ] Push to GitHub and record 10-minute demo video
