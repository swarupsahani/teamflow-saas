"""Immutable tenant-scoped audit log model."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.tenancy.models import TenantScopedModel


class AuditLog(TenantScopedModel):
    """Records security-relevant actions (login, role changes, deletes, OAuth & webhook updates)."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=80, db_index=True)
    resource_type = models.CharField(max_length=60, blank=True, default="")
    resource_id = models.CharField(max_length=64, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict)

    class Meta:
        db_table = "audit_logs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["tenant", "action", "-created_at"], name="idx_audit_action"),
        ]

    def __str__(self) -> str:
        return f"{self.action} ({self.tenant_id})"
