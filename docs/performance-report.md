# TeamFlow SaaS — Performance Report & Pool Sizing

> **Status:** Targets and methodology are defined below. Actual benchmark figures, flame graph SVG, and Jaeger trace screenshots **must be captured from a live Docker Compose run** (no results are fabricated here).

## 1. Acceptance Targets (200 Concurrent Users)

| Metric | Target | Observed | Pass? |
| --- | --- | --- | --- |
| Cached reads (`GET /api/dashboard/stats/`) p95 | `< 250 ms` | *Pending live run* | — |
| Writes (`POST /api/v1/projects`) p95 | `< 600 ms` | *Pending live run* | — |
| Error rate (excluding expected 429s if rate-limited) | `< 1%` | *Pending live run* | — |
| Service-layer test coverage | `>= 80%` | *Pending CI run* | — |

## 2. Connection Pool Sizing Calculation

Initial application-side upper bound budget targeting PostgreSQL via **PgBouncer (`pool_mode = transaction`)**:

| Component | Processes / Workers | Pool / Concurrency per Worker | Max App Connections |
| --- | --- | --- | --- |
| FastAPI (`api`) | 4 Uvicorn workers | `FASTAPI_DB_POOL_SIZE=5` | 20 |
| Django (`web`) | 2 Gunicorn/Uvicorn workers | `CONN_MAX_AGE=0` (~5 concurrent/worker) | 10 |
| Celery (`worker` + `worker-slow`) | 4 + 2 tasks | 1 conn/active task | 6 |
| Migrations / Admin reserve | — | — | 4 |
| **Total app-side budget** | — | — | **40** |

PgBouncer configuration (`infrastructure/pgbouncer/pgbouncer.ini`):
- `max_client_conn = 200`
- `default_pool_size = 20`
- `reserve_pool_size = 5`
- `pool_mode = transaction`
- FastAPI sets `statement_cache_size=0` for `asyncpg` compatibility with transaction pooling.

## 3. Reproducing the Load Test

```bash
# Ensure stack and seed data are running
docker compose up --build -d
docker compose --profile seed run --rm seed

# Run 2-minute Locust test at 200 users
locust -f tests/performance/locustfile.py \
  --host https://localhost:8443 \
  --users 200 --spawn-rate 20 --run-time 2m \
  --headless --csv locust_stats
```

## 4. Capturing a Flame Graph (`py-spy`)

```bash
# Inside the running FastAPI or Django container (with SYS_PTRACE enabled for profiling only)
py-spy record -o flamegraph.svg --duration 30 --pid 1
```

## 5. Capturing Distributed Trace Evidence

1. Call `POST https://localhost:8443/api/invitations/` (triggers Celery task `send_invitation_email`).
2. Open Jaeger at `http://localhost:16686`.
3. Select service `teamflow-web`, click **Find Traces**, and screenshot the trace spanning:
   - `teamflow-web` HTTP span
   - PostgreSQL query span
   - Redis broker enqueue span
   - `teamflow-worker-default` Celery task span
