"""Celery 5 application configuration for TeamFlow SaaS.

Security hardening:
- JSON-only serialization (no pickle).
- Explicit `default` and `slow` queues.
- Late acks + reject on worker lost for reliability.
- OpenTelemetry trace context propagation across HTTP -> Broker -> Worker.
"""

from __future__ import annotations

import os

from celery import Celery
from celery.signals import worker_process_init

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

app = Celery("teamflow")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()


@worker_process_init.connect
def _init_worker_observability(**kwargs: object) -> None:
    from config.observability import configure_otel, configure_structlog

    configure_structlog(
        service_name=os.getenv("OTEL_SERVICE_NAME", "teamflow-worker"),
        json_logs=os.getenv("LOG_JSON", "true").lower() == "true",
    )
    configure_otel(
        service_name=os.getenv("OTEL_SERVICE_NAME", "teamflow-worker"),
        instrument_django=False,
    )
