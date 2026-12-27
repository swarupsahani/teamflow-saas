from __future__ import annotations

from django.contrib import admin

from apps.billing.models import BillingAccount, UsageRecord


@admin.register(BillingAccount)
class BillingAccountAdmin(admin.ModelAdmin):
    list_display = ("tenant", "plan", "status", "updated_at")


@admin.register(UsageRecord)
class UsageRecordAdmin(admin.ModelAdmin):
    list_display = ("tenant", "date", "request_count", "project_count", "task_count")
    list_filter = ("date",)
