"""HTTP middleware emitting request IDs, Prometheus metrics, and structured access logs."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable

import structlog
from django.http import HttpRequest, HttpResponse
from prometheus_client import Counter, Histogram

logger = structlog.get_logger(__name__)

HTTP_REQUESTS = Counter(
    "teamflow_http_requests_total",
    "Total HTTP requests handled by Django",
    ["service", "method", "status"],
)
HTTP_LATENCY = Histogram(
    "teamflow_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "method"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)


class RequestObservabilityMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        try:
            response = self.get_response(request)
        finally:
            duration = time.perf_counter() - start
            HTTP_LATENCY.labels(service="teamflow-web", method=request.method).observe(duration)

        HTTP_REQUESTS.labels(
            service="teamflow-web",
            method=request.method,
            status=str(response.status_code),
        ).inc()
        response["X-Request-ID"] = request_id
        logger.info(
            "http_request",
            method=request.method,
            path=request.path,
            status=response.status_code,
            duration_ms=round(duration * 1000, 2),
        )
        structlog.contextvars.unbind_contextvars("request_id")
        return response
