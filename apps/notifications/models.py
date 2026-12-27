from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.tenancy.models import TenantScopedModel


class Notification(TenantScopedModel):
    """Persistent user notification mirrored over the tenant WebSocket group."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    event = models.CharField(max_length=80)
    message = models.CharField(max_length=500)
    payload = models.JSONField(default=dict)
    is_read = models.BooleanField(default=False, db_index=True)

    class Meta:
        db_table = "notifications"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["tenant", "user", "is_read", "-created_at"], name="idx_notif_user"
            ),
        ]

    def __str__(self) -> str:
        return f"Notification({self.event} -> {self.user_id})"
