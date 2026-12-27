from __future__ import annotations

import uuid

from apps.audit.services import AuditService
from apps.comments.models import Comment
from apps.comments.repositories import CommentRepository
from apps.tasks.repositories import TaskRepository
from apps.tenancy.cache import TenantDashboardCacheService
from apps.tenancy.exceptions import ForbiddenError, ResourceNotFoundError
from apps.tenancy.models import RoleName
from apps.tenancy.pagination import apply_keyset_pagination
from apps.tenancy.rls import tenant_db_context

ALLOWED_COMMENT_SORTS = {"created_at", "updated_at"}


class CommentService:
    @staticmethod
    def list_comments(
        *,
        tenant_id: str | uuid.UUID,
        task_id: str | None = None,
        sort: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> tuple[list[Comment], str | None, bool]:
        with tenant_db_context(tenant_id):
            qs = CommentRepository.list_for_tenant(tenant_id, task_id=task_id)
            return apply_keyset_pagination(
                qs,
                sort_param=sort,
                allowed_sorts=ALLOWED_COMMENT_SORTS,
                default_sort="created_at",
                cursor=cursor,
                limit=limit,
            )

    @staticmethod
    def get_comment(tenant_id: str | uuid.UUID, comment_id: str | uuid.UUID) -> Comment:
        with tenant_db_context(tenant_id):
            comment = CommentRepository.get_by_id(tenant_id, comment_id)
            if comment is None:
                raise ResourceNotFoundError("Comment not found.")
            return comment

    @staticmethod
    def create_comment(
        *,
        tenant_id: str | uuid.UUID,
        actor,
        task_id: str | uuid.UUID,
        content: str,
    ) -> Comment:
        with tenant_db_context(tenant_id):
            task = TaskRepository.get_by_id(tenant_id, task_id)
            if task is None:
                raise ResourceNotFoundError("Task not found in this workspace.")
            comment = Comment.objects.create(
                tenant_id=tenant_id,
                task=task,
                author=actor,
                content=content.strip(),
            )
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            return comment

    @staticmethod
    def update_comment(
        *,
        tenant_id: str | uuid.UUID,
        comment_id: str | uuid.UUID,
        actor,
        actor_role: str,
        content: str,
    ) -> Comment:
        with tenant_db_context(tenant_id):
            comment = CommentRepository.get_by_id(tenant_id, comment_id)
            if comment is None:
                raise ResourceNotFoundError("Comment not found.")
            if (
                actor_role == RoleName.MEMBER
                and actor is not None
                and comment.author_id != actor.id
            ):
                raise ForbiddenError("Members can only edit their own comments.")
            comment.content = content.strip()
            comment.save(update_fields=["content", "updated_at"])
            return comment

    @staticmethod
    def delete_comment(
        *,
        tenant_id: str | uuid.UUID,
        comment_id: str | uuid.UUID,
        actor,
        actor_role: str,
        ip_address: str | None = None,
    ) -> None:
        with tenant_db_context(tenant_id):
            comment = CommentRepository.get_by_id(tenant_id, comment_id)
            if comment is None:
                raise ResourceNotFoundError("Comment not found.")
            if (
                actor_role == RoleName.MEMBER
                and actor is not None
                and comment.author_id != actor.id
            ):
                raise ForbiddenError("Members can only delete their own comments.")
            cid = str(comment.id)
            comment.delete()
            TenantDashboardCacheService.invalidate_on_commit(tenant_id)
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="comment.deleted",
                resource_type="comment",
                resource_id=cid,
                ip_address=ip_address,
                metadata={},
            )
