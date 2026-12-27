from __future__ import annotations

import uuid

from apps.audit.services import AuditService
from apps.notifications.services import NotificationService
from apps.projects.repositories import ProjectRepository
from apps.tasks.models import Task, TaskStatus
from apps.tasks.repositories import TaskRepository
from apps.tenancy.cache import TenantDashboardCacheService
from apps.tenancy.exceptions import ForbiddenError, ResourceNotFoundError
from apps.tenancy.models import RoleName
from apps.tenancy.pagination import apply_keyset_pagination
from apps.tenancy.rls import tenant_db_context
from apps.webhooks.services import WebhookService

ALLOWED_TASK_SORTS = {"created_at", "updated_at", "title", "status", "priority", "due_date"}


class TaskService:
    @staticmethod
    def list_tasks(
        *,
        tenant_id: str | uuid.UUID,
        project_id: str | None = None,
        status_filter: str | None = None,
        priority: str | None = None,
        assignee_id: str | None = None,
        sort: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[Task], str | None, bool]:
        with tenant_db_context(tenant_id):
            qs = TaskRepository.list_for_tenant(
                tenant_id,
                project_id=project_id,
                status_filter=status_filter,
                priority=priority,
                assignee_id=assignee_id,
            )
            return apply_keyset_pagination(
                qs,
                sort_param=sort,
                allowed_sorts=ALLOWED_TASK_SORTS,
                default_sort="-created_at",
                cursor=cursor,
                limit=limit,
            )

    @staticmethod
    def get_task(tenant_id: str | uuid.UUID, task_id: str | uuid.UUID) -> Task:
        with tenant_db_context(tenant_id):
            task = TaskRepository.get_by_id(tenant_id, task_id)
            if task is None:
                raise ResourceNotFoundError("Task not found.")
            return task

    @staticmethod
    def create_task(
        *,
        tenant_id: str | uuid.UUID,
        actor,
        project_id: str | uuid.UUID,
        title: str,
        description: str = "",
        assignee_id: str | uuid.UUID | None = None,
        status: str = "open",
        priority: str = "medium",
        due_date=None,
    ) -> Task:
        with tenant_db_context(tenant_id):
            project = ProjectRepository.get_by_id(tenant_id, project_id)
            if project is None:
                raise ResourceNotFoundError("Project not found in this workspace.")

            task = Task.objects.create(
                tenant_id=tenant_id,
                project=project,
                title=title.strip(),
                description=description,
                assignee_id=assignee_id,
                created_by=actor,
                status=status,
                priority=priority,
                due_date=due_date,
            )
            payload = {
                "task_id": str(task.id),
                "project_id": str(project.id),
                "title": task.title,
                "status": task.status,
                "assignee_id": str(assignee_id) if assignee_id else None,
            }
            NotificationService.broadcast_event(
                tenant_id=tenant_id,
                event="task.created",
                data=payload,
            )
            if assignee_id:
                NotificationService.create_notification(
                    tenant_id=tenant_id,
                    user_id=assignee_id,
                    event="task.assigned",
                    message=f"You were assigned task '{task.title}'.",
                    payload=payload,
                )
            WebhookService.enqueue_event(tenant_id=tenant_id, event="task.created", payload=payload)
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            return task

    @staticmethod
    def update_task(
        *,
        tenant_id: str | uuid.UUID,
        task_id: str | uuid.UUID,
        actor,
        actor_role: str,
        updates: dict,
    ) -> Task:
        with tenant_db_context(tenant_id):
            task = TaskRepository.get_by_id(tenant_id, task_id)
            if task is None:
                raise ResourceNotFoundError("Task not found.")

            # Object-level permission check for members
            if (
                actor_role == RoleName.MEMBER
                and actor is not None
                and task.assignee_id != actor.id
                and task.created_by_id != actor.id
            ):
                raise ForbiddenError(
                    "Members can only modify tasks assigned to or created by them."
                )

            previous_status = task.status
            previous_assignee = task.assignee_id
            for field in ("title", "description", "status", "priority", "due_date", "assignee_id"):
                if field in updates:
                    setattr(task, field, updates[field])
            task.save()

            payload = {
                "task_id": str(task.id),
                "title": task.title,
                "status": task.status,
                "assignee_id": str(task.assignee_id) if task.assignee_id else None,
            }
            if previous_status != TaskStatus.DONE and task.status == TaskStatus.DONE:
                NotificationService.broadcast_event(
                    tenant_id=tenant_id, event="task.completed", data=payload
                )
            if task.assignee_id and task.assignee_id != previous_assignee:
                NotificationService.broadcast_event(
                    tenant_id=tenant_id, event="task.assigned", data=payload
                )
            WebhookService.enqueue_event(tenant_id=tenant_id, event="task.updated", payload=payload)
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            return task

    @staticmethod
    def delete_task(
        *,
        tenant_id: str | uuid.UUID,
        task_id: str | uuid.UUID,
        actor,
        ip_address: str | None = None,
    ) -> None:
        with tenant_db_context(tenant_id):
            task = TaskRepository.get_by_id(tenant_id, task_id)
            if task is None:
                raise ResourceNotFoundError("Task not found.")
            tid = str(task.id)
            title = task.title
            task.delete()
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="task.deleted",
                resource_type="task",
                resource_id=tid,
                ip_address=ip_address,
                metadata={"title": title},
            )
