from __future__ import annotations

import uuid

from django.db.models import QuerySet

from apps.projects.models import Project


class ProjectRepository:
    @staticmethod
    def list_for_tenant(
        tenant_id: str | uuid.UUID,
        *,
        status_filter: str | None = None,
        search: str | None = None,
    ) -> QuerySet[Project]:
        qs = Project.objects.select_related("created_by").filter(tenant_id=tenant_id)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if search:
            qs = qs.filter(name__icontains=search)
        return qs

    @staticmethod
    def get_by_id(tenant_id: str | uuid.UUID, project_id: str | uuid.UUID) -> Project | None:
        return (
            Project.objects.select_related("created_by")
            .filter(tenant_id=tenant_id, id=project_id)
            .first()
        )
