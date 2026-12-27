from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.tasks.models import Task
from apps.tenancy.models import TenantScopedModel


class Comment(TenantScopedModel):
    """Discussion comment attached to a task within a tenant."""

    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="comments",
    )
    content = models.TextField()

    class Meta:
        db_table = "comments"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["tenant", "task", "created_at"], name="idx_comment_task"),
        ]

    def __str__(self) -> str:
        return f"Comment({self.id} on {self.task_id})"
