"""FastAPI Public API v1 entrypoint with OpenTelemetry, Prometheus, and structlog."""

from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import text

from config.observability import configure_otel, configure_structlog
from public_api.config import get_settings
from public_api.database import engine
from public_api.routers.v1 import comments, oauth, projects, tasks

settings = get_settings()
configure_structlog(service_name=settings.otel_service_name, json_logs=settings.log_json)
logger = structlog.get_logger(__name__)

API_REQUESTS = Counter(
    "teamflow_api_requests_total",
    "Total HTTP requests handled by FastAPI",
    ["method", "status"],
)
API_LATENCY = Histogram(
    "teamflow_api_request_duration_seconds",
    "FastAPI request latency in seconds",
    ["method"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_otel(service_name=settings.otel_service_name, instrument_django=False)
    try:
        from opentelemetry.instrumentation.asyncpg import AsyncPGInstrumentor
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        FastAPIInstrumentor.instrument_app(app)
        SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine)
        AsyncPGInstrumentor().instrument()
    except Exception:
        pass
    yield
    await engine.dispose()


app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description=(
        "High-throughput async Public API v1 for TeamFlow SaaS backed by SQLAlchemy 2 + asyncpg "
        "over PostgreSQL with Row-Level Security, OAuth2 client-credentials auth, idempotency keys, "
        "keyset pagination, and Redis per-tenant rate limiting."
    ),
    openapi_url="/api/v1/openapi.json",
    docs_url="/api/v1/docs",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
)


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    structlog.contextvars.bind_contextvars(request_id=request_id)
    start = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        duration = time.perf_counter() - start
        API_LATENCY.labels(method=request.method).observe(duration)

    API_REQUESTS.labels(method=request.method, status=str(response.status_code)).inc()
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "api_request",
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        duration_ms=round(duration * 1000, 2),
    )
    structlog.contextvars.unbind_contextvars("request_id")
    return response


@app.get("/health/live", tags=["Health"])
async def health_live():
    return {"status": "ok", "service": settings.otel_service_name}


@app.get("/health/ready", tags=["Health"])
async def health_ready():
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    return {"status": "ready", "service": settings.otel_service_name}


@app.get("/metrics", include_in_schema=False)
async def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.include_router(oauth.router, prefix="/api/v1")
app.include_router(projects.router, prefix="/api/v1")
app.include_router(tasks.router, prefix="/api/v1")
app.include_router(comments.router, prefix="/api/v1")
