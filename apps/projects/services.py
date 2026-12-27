from __future__ import annotations

import uuid

from apps.audit.services import AuditService
from apps.notifications.services import NotificationService
from apps.projects.models import Project
from apps.projects.repositories import ProjectRepository
from apps.tenancy.cache import TenantDashboardCacheService
from apps.tenancy.exceptions import ResourceNotFoundError
from apps.tenancy.pagination import apply_keyset_pagination
from apps.tenancy.rls import tenant_db_context
from apps.webhooks.services import WebhookService

ALLOWED_PROJECT_SORTS = {"created_at", "updated_at", "name", "status"}


class ProjectService:
    @staticmethod
    def list_projects(
        *,
        tenant_id: str | uuid.UUID,
        status_filter: str | None = None,
        search: str | None = None,
        sort: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[Project], str | None, bool]:
        with tenant_db_context(tenant_id):
            qs = ProjectRepository.list_for_tenant(
                tenant_id, status_filter=status_filter, search=search
            )
            return apply_keyset_pagination(
                qs,
                sort_param=sort,
                allowed_sorts=ALLOWED_PROJECT_SORTS,
                default_sort="-created_at",
                cursor=cursor,
                limit=limit,
            )

    @staticmethod
    def get_project(tenant_id: str | uuid.UUID, project_id: str | uuid.UUID) -> Project:
        with tenant_db_context(tenant_id):
            project = ProjectRepository.get_by_id(tenant_id, project_id)
            if project is None:
                raise ResourceNotFoundError("Project not found.")
            return project

    @staticmethod
    def create_project(
        *,
        tenant_id: str | uuid.UUID,
        actor,
        name: str,
        description: str = "",
        status: str = "active",
        ip_address: str | None = None,
    ) -> Project:
        with tenant_db_context(tenant_id):
            project = Project.objects.create(
                tenant_id=tenant_id,
                name=name.strip(),
                description=description,
                status=status,
                created_by=actor,
            )
            payload = {
                "project_id": str(project.id),
                "name": project.name,
                "status": project.status,
            }
            NotificationService.broadcast_event(
                tenant_id=tenant_id,
                event="project.created",
                data=payload,
            )
            WebhookService.enqueue_event(
                tenant_id=tenant_id, event="project.created", payload=payload
            )
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="project.created",
                resource_type="project",
                resource_id=project.id,
                ip_address=ip_address,
                metadata={"name": project.name},
            )
            return project

    @staticmethod
    def update_project(
        *,
        tenant_id: str | uuid.UUID,
        project_id: str | uuid.UUID,
        actor,
        updates: dict,
        ip_address: str | None = None,
    ) -> Project:
        with tenant_db_context(tenant_id):
            project = ProjectRepository.get_by_id(tenant_id, project_id)
            if project is None:
                raise ResourceNotFoundError("Project not found.")
            for field in ("name", "description", "status"):
                if field in updates:
                    setattr(project, field, updates[field])
            project.save()
            payload = {
                "project_id": str(project.id),
                "name": project.name,
                "status": project.status,
            }
            NotificationService.broadcast_event(
                tenant_id=tenant_id,
                event="project.updated",
                data=payload,
            )
            WebhookService.enqueue_event(
                tenant_id=tenant_id, event="project.updated", payload=payload
            )
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="project.updated",
                resource_type="project",
                resource_id=project.id,
                ip_address=ip_address,
                metadata={"updated_fields": sorted(updates.keys())},
            )
            return project

    @staticmethod
    def delete_project(
        *,
        tenant_id: str | uuid.UUID,
        project_id: str | uuid.UUID,
        actor,
        ip_address: str | None = None,
    ) -> None:
        with tenant_db_context(tenant_id):
            project = ProjectRepository.get_by_id(tenant_id, project_id)
            if project is None:
                raise ResourceNotFoundError("Project not found.")
            pid = str(project.id)
            name = project.name
            project.delete()
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="project.deleted",
                resource_type="project",
                resource_id=pid,
                ip_address=ip_address,
                metadata={"name": name},
            )
            WebhookService.enqueue_event(
                tenant_id=tenant_id,
                event="project.deleted",
                payload={"project_id": pid, "name": name},
            )
