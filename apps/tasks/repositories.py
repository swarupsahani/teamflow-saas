from __future__ import annotations

import uuid

from django.db.models import QuerySet

from apps.tasks.models import Task


class TaskRepository:
    @staticmethod
    def list_for_tenant(
        tenant_id: str | uuid.UUID,
        *,
        project_id: str | None = None,
        status_filter: str | None = None,
        priority: str | None = None,
        assignee_id: str | None = None,
    ) -> QuerySet[Task]:
        qs = Task.objects.select_related("project", "assignee", "created_by").filter(
            tenant_id=tenant_id
        )
        if project_id:
            qs = qs.filter(project_id=uuid.UUID(project_id))
        if status_filter:
            qs = qs.filter(status=status_filter)
        if priority:
            qs = qs.filter(priority=priority)
        if assignee_id:
            qs = qs.filter(assignee_id=uuid.UUID(assignee_id))
        return qs

    @staticmethod
    def get_by_id(tenant_id: str | uuid.UUID, task_id: str | uuid.UUID) -> Task | None:
        return (
            Task.objects.select_related("project", "assignee", "created_by")
            .filter(tenant_id=tenant_id, id=task_id)
            .first()
        )
