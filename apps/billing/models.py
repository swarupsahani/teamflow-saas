from __future__ import annotations

from django.db import models

from apps.tenancy.models import TenantPlan, TenantScopedModel


class BillingStatus(models.TextChoices):
    ACTIVE = "active", "Active"
    PAST_DUE = "past_due", "Past Due"
    CANCELED = "canceled", "Canceled"


class BillingAccount(TenantScopedModel):
    """Per-tenant subscription/billing state owned by Django."""

    plan = models.CharField(
        max_length=20,
        choices=TenantPlan.choices,
        default=TenantPlan.FREE,
    )
    status = models.CharField(
        max_length=20,
        choices=BillingStatus.choices,
        default=BillingStatus.ACTIVE,
    )
    billing_email = models.EmailField(blank=True, default="")

    class Meta:
        db_table = "billing_accounts"
        constraints = [
            models.UniqueConstraint(fields=["tenant"], name="uniq_billing_account_tenant"),
        ]

    def __str__(self) -> str:
        return f"Billing({self.tenant_id}: {self.plan}/{self.status})"


class UsageRecord(TenantScopedModel):
    """Daily aggregated usage metrics per tenant populated by the Celery chord workflow."""

    date = models.DateField(db_index=True)
    request_count = models.PositiveIntegerField(default=0)
    project_count = models.PositiveIntegerField(default=0)
    task_count = models.PositiveIntegerField(default=0)
    comment_count = models.PositiveIntegerField(default=0)
    active_members = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "usage_records"
        ordering = ["-date"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "date"], name="uniq_usage_tenant_date"),
        ]

    def __str__(self) -> str:
        return f"Usage({self.tenant_id} @ {self.date})"
