from __future__ import annotations

import uuid

from django.db.models import QuerySet

from apps.comments.models import Comment


class CommentRepository:
    @staticmethod
    def list_for_tenant(
        tenant_id: str | uuid.UUID,
        *,
        task_id: str | None = None,
    ) -> QuerySet[Comment]:
        qs = Comment.objects.select_related("task", "author").filter(tenant_id=tenant_id)
        if task_id:
            qs = qs.filter(task_id=uuid.UUID(task_id))
        return qs

    @staticmethod
    def get_by_id(tenant_id: str | uuid.UUID, comment_id: str | uuid.UUID) -> Comment | None:
        return (
            Comment.objects.select_related("task", "author")
            .filter(tenant_id=tenant_id, id=comment_id)
            .first()
        )
