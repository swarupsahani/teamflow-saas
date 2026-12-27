from __future__ import annotations

from django.contrib import admin

from apps.audit.models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "tenant", "actor", "resource_type", "created_at")
    list_filter = ("action", "resource_type")
    readonly_fields = (
        "tenant",
        "actor",
        "action",
        "resource_type",
        "resource_id",
        "ip_address",
        "metadata",
        "created_at",
    )
