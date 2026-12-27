"""Chord-based nightly usage aggregation per tenant (runs on Celery `slow` queue)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import structlog
from celery import chord, shared_task
from django.db import connection
from django.utils import timezone
from prometheus_client import Histogram

from apps.billing.models import UsageRecord
from apps.comments.models import Comment
from apps.projects.models import Project
from apps.tasks.models import Task
from apps.tenancy.models import Membership, Tenant
from apps.tenancy.rls import tenant_db_context

logger = structlog.get_logger(__name__)

TASK_DURATION = Histogram(
    "teamflow_celery_task_duration_seconds",
    "Celery task execution time in seconds",
    ["task_name"],
)


def _count_api_requests(tenant_id: str, target_date: date) -> int:
    """Read request counts from FastAPI's optional api_request_logs table if present."""
    if connection.vendor != "postgresql":
        return 0
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT EXISTS (
                SELECT FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'api_request_logs'
            )
            """
        )
        if not cursor.fetchone()[0]:
            return 0
        cursor.execute(
            """
            SELECT COUNT(*) FROM api_request_logs
            WHERE tenant_id = %s AND created_at::date = %s
            """,
            [tenant_id, target_date],
        )
        return int(cursor.fetchone()[0])


@shared_task(bind=True, max_retries=2, queue="slow")
def aggregate_tenant_usage(self, tenant_id: str, target_date_iso: str) -> dict[str, Any]:
    """Fan-out worker task aggregating daily metrics for a single tenant under RLS."""
    target_date = date.fromisoformat(target_date_iso)
    with TASK_DURATION.labels(task_name="aggregate_tenant_usage").time():
        with tenant_db_context(tenant_id):
            project_count = Project.objects.filter(tenant_id=tenant_id).count()
            task_count = Task.objects.filter(tenant_id=tenant_id).count()
            comment_count = Comment.objects.filter(tenant_id=tenant_id).count()
            active_members = Membership.objects.filter(
                tenant_id=tenant_id, is_active=True
            ).count()
            request_count = _count_api_requests(tenant_id, target_date)

            UsageRecord.objects.update_or_create(
                tenant_id=tenant_id,
                date=target_date,
                defaults={
                    "request_count": request_count,
                    "project_count": project_count,
                    "task_count": task_count,
                    "comment_count": comment_count,
                    "active_members": active_members,
                },
            )
    result = {
        "tenant_id": tenant_id,
        "date": target_date_iso,
        "request_count": request_count,
        "project_count": project_count,
        "task_count": task_count,
        "comment_count": comment_count,
        "active_members": active_members,
    }
    logger.info("tenant_usage_aggregated", **result)
    return result


@shared_task(queue="slow")
def finalize_nightly_usage(results: list[dict[str, Any]], target_date_iso: str) -> dict[str, Any]:
    """Chord callback consolidating nightly per-tenant usage aggregation results."""
    summary = {
        "date": target_date_iso,
        "tenants_processed": len(results),
        "total_requests": sum(r.get("request_count", 0) for r in results),
        "total_projects": sum(r.get("project_count", 0) for r in results),
        "total_tasks": sum(r.get("task_count", 0) for r in results),
        "total_comments": sum(r.get("comment_count", 0) for r in results),
    }
    logger.info("nightly_usage_chord_completed", **summary)
    return summary


@shared_task(queue="slow")
def schedule_nightly_usage_aggregation(target_date_iso: str | None = None) -> dict[str, Any]:
    """Celery Beat entrypoint launching a parallel chord across all active tenants."""
    target_iso = target_date_iso or (timezone.now().date() - timedelta(days=1)).isoformat()
    tenant_ids = [str(tid) for tid in Tenant.objects.filter(is_active=True).values_list("id", flat=True)]
    if not tenant_ids:
        return {"date": target_iso, "tenants_scheduled": 0}

    header = [aggregate_tenant_usage.s(tid, target_iso) for tid in tenant_ids]
    callback = finalize_nightly_usage.s(target_iso)
    chord(header)(callback)
    logger.info("nightly_usage_chord_dispatched", date=target_iso, tenants_scheduled=len(tenant_ids))
    return {"date": target_iso, "tenants_scheduled": len(tenant_ids)}
