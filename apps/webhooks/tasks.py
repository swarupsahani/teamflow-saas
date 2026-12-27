"""Celery task delivering signed webhooks with SSRF checks, timeouts, size caps, and backoff."""

from __future__ import annotations

import time
from datetime import timedelta

import httpx
import structlog
from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.tenancy.rls import tenant_db_context
from apps.webhooks.models import DeliveryStatus, WebhookDelivery
from apps.webhooks.services import WebhookService, sign_webhook_payload
from apps.webhooks.ssrf import UnsafeWebhookURLError, validate_webhook_url

logger = structlog.get_logger(__name__)


@shared_task(bind=True, max_retries=5, queue="slow")
def deliver_webhook(self, *, delivery_id: str, tenant_id: str) -> dict[str, object]:
    with tenant_db_context(tenant_id):
        delivery = (
            WebhookDelivery.objects.select_related("endpoint")
            .filter(tenant_id=tenant_id, id=delivery_id)
            .first()
        )
        if delivery is None:
            return {"status": "missing"}
        endpoint = delivery.endpoint
        url = endpoint.url
        secret = endpoint.secret
        event = delivery.event
        payload = delivery.payload
        delivery.attempts += 1
        delivery.save(update_fields=["attempts", "updated_at"])

    # Re-validate destination at delivery time to defend against DNS rebinding
    try:
        validate_webhook_url(url, allow_http=settings.WEBHOOK_ALLOW_HTTP_IN_DEV)
    except UnsafeWebhookURLError as exc:
        with tenant_db_context(tenant_id):
            WebhookDelivery.objects.filter(tenant_id=tenant_id, id=delivery_id).update(
                status=DeliveryStatus.FAILED,
                last_error=f"SSRF check blocked delivery: {exc}",
            )
        logger.warning("webhook_ssrf_blocked", delivery_id=delivery_id, tenant_id=tenant_id, error=str(exc))
        return {"status": "blocked", "reason": str(exc)}

    body = WebhookService.serialize_envelope(event, payload, delivery_id)
    timestamp = str(int(time.time()))
    signature = sign_webhook_payload(secret, timestamp, body)
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "TeamFlow-Webhooks/1.0",
        "X-TeamFlow-Event": event,
        "X-TeamFlow-Delivery": delivery_id,
        "X-TeamFlow-Signature": signature,
    }

    try:
        with httpx.Client(
            timeout=settings.WEBHOOK_TIMEOUT_SECONDS,
            follow_redirects=False,  # Never follow redirects that could jump to internal hosts
        ) as client:
            with client.stream("POST", url, content=body, headers=headers) as response:
                # Enforce response body size cap
                read_bytes = 0
                for chunk in response.iter_bytes():
                    read_bytes += len(chunk)
                    if read_bytes > settings.WEBHOOK_MAX_RESPONSE_BYTES:
                        raise ValueError("Webhook response exceeded maximum allowed size.")

                if 200 <= response.status_code < 300:
                    with tenant_db_context(tenant_id):
                        WebhookDelivery.objects.filter(tenant_id=tenant_id, id=delivery_id).update(
                            status=DeliveryStatus.SUCCEEDED,
                            response_status=response.status_code,
                            last_error="",
                            next_retry_at=None,
                        )
                    return {"status": "succeeded", "http_status": response.status_code}
                raise RuntimeError(f"Non-2xx status code: {response.status_code}")
    except Exception as exc:
        countdown = min(3600, (2 ** self.request.retries) * 15)
        next_retry = timezone.now() + timedelta(seconds=countdown)
        is_final = self.request.retries >= self.max_retries
        with tenant_db_context(tenant_id):
            WebhookDelivery.objects.filter(tenant_id=tenant_id, id=delivery_id).update(
                status=DeliveryStatus.FAILED if is_final else DeliveryStatus.PENDING,
                last_error=str(exc)[:500],
                next_retry_at=None if is_final else next_retry,
            )
        if not is_final:
            raise self.retry(exc=exc, countdown=countdown) from exc
        logger.error("webhook_delivery_exhausted", delivery_id=delivery_id, tenant_id=tenant_id)
        return {"status": "failed", "error": str(exc)}
