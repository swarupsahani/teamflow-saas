"""Integration tests for Celery chord aggregation, Beat cleanups, and webhook retries."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from apps.billing.models import UsageRecord
from apps.billing.tasks import aggregate_tenant_usage, finalize_nightly_usage
from apps.identity.models import RefreshToken
from apps.identity.tasks import cleanup_expired_refresh_tokens
from apps.projects.services import ProjectService
from apps.tasks.services import TaskService
from apps.webhooks.models import DeliveryStatus, WebhookDelivery, WebhookEndpoint
from apps.webhooks.tasks import deliver_webhook


@pytest.mark.django_db
def test_nightly_usage_aggregation_and_chord_callback_idempotent(tenant_a, tenant_b):
    proj = ProjectService.create_project(
        tenant_id=tenant_a["tenant"].id, actor=tenant_a["user"], name="Billing Proj"
    )
    TaskService.create_task(
        tenant_id=tenant_a["tenant"].id, actor=tenant_a["user"], project_id=proj.id, title="Task 1"
    )
    target_iso = timezone.now().date().isoformat()

    res_a = aggregate_tenant_usage(str(tenant_a["tenant"].id), target_iso)
    res_b = aggregate_tenant_usage(str(tenant_b["tenant"].id), target_iso)
    # Run twice to confirm idempotency
    res_a_repeat = aggregate_tenant_usage(str(tenant_a["tenant"].id), target_iso)
    assert res_a_repeat["project_count"] == res_a["project_count"] == 1
    assert UsageRecord.objects.filter(tenant=tenant_a["tenant"]).count() == 1

    summary = finalize_nightly_usage([res_a, res_b], target_iso)
    assert summary["tenants_processed"] == 2
    assert summary["total_projects"] == 1
    assert summary["total_tasks"] == 1


@pytest.mark.django_db
def test_cleanup_expired_refresh_tokens(tenant_a):
    RefreshToken.objects.create(
        user=tenant_a["user"],
        tenant=tenant_a["tenant"],
        token_hash="expired-hash-001",
        expires_at=timezone.now() - timedelta(hours=1),
    )
    result = cleanup_expired_refresh_tokens()
    assert result["deleted"] >= 1
    assert not RefreshToken.objects.filter(token_hash="expired-hash-001").exists()


@pytest.mark.django_db
def test_webhook_delivery_blocks_ssrf_destination(tenant_a):
    ep = WebhookEndpoint.objects.create(
        tenant=tenant_a["tenant"],
        url="https://169.254.169.254/latest/meta-data/",
        secret="whsec_test",
        events=["project.created"],
        is_active=True,
    )
    delivery = WebhookDelivery.objects.create(
        tenant=tenant_a["tenant"],
        endpoint=ep,
        event="project.created",
        payload={"project_id": "123"},
        status=DeliveryStatus.PENDING,
    )
    with patch("apps.webhooks.tasks.httpx.Client") as mock_http:
        result = deliver_webhook(delivery_id=str(delivery.id), tenant_id=str(tenant_a["tenant"].id))
        mock_http.assert_not_called()
    assert result["status"] == "blocked"
    delivery.refresh_from_db()
    assert delivery.status == DeliveryStatus.FAILED
