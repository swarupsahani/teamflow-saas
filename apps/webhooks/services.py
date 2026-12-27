from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import uuid
from typing import Any

from django.conf import settings
from django.db import transaction

from apps.audit.services import AuditService
from apps.tenancy.exceptions import DomainError, ResourceNotFoundError
from apps.tenancy.rls import tenant_db_context
from apps.webhooks.models import DeliveryStatus, WebhookDelivery, WebhookEndpoint
from apps.webhooks.ssrf import UnsafeWebhookURLError, validate_webhook_url


def sign_webhook_payload(secret: str, timestamp: str, body: bytes) -> str:
    signed_content = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


class WebhookService:
    @staticmethod
    def create_endpoint(
        *,
        tenant_id: str | uuid.UUID,
        actor,
        url: str,
        events: list[str],
        ip_address: str | None = None,
    ) -> WebhookEndpoint:
        try:
            validate_webhook_url(url, allow_http=settings.WEBHOOK_ALLOW_HTTP_IN_DEV)
        except UnsafeWebhookURLError as exc:
            raise DomainError(str(exc)) from exc

        secret = f"whsec_{secrets.token_urlsafe(24)}"
        with tenant_db_context(tenant_id):
            endpoint = WebhookEndpoint.objects.create(
                tenant_id=tenant_id,
                url=url.strip(),
                secret=secret,
                events=sorted(set(events)),
                is_active=True,
            )
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="webhook.created",
                resource_type="webhook_endpoint",
                resource_id=endpoint.id,
                ip_address=ip_address,
                metadata={"url": endpoint.url, "events": endpoint.events},
            )
        return endpoint

    @staticmethod
    def delete_endpoint(
        *,
        tenant_id: str | uuid.UUID,
        endpoint_id: str | uuid.UUID,
        actor,
        ip_address: str | None = None,
    ) -> None:
        with tenant_db_context(tenant_id):
            endpoint = WebhookEndpoint.objects.filter(tenant_id=tenant_id, id=endpoint_id).first()
            if endpoint is None:
                raise ResourceNotFoundError("Webhook endpoint not found.")
            url = endpoint.url
            endpoint.delete()
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id if actor else None,
                action="webhook.deleted",
                resource_type="webhook_endpoint",
                resource_id=endpoint_id,
                ip_address=ip_address,
                metadata={"url": url},
            )

    @staticmethod
    def enqueue_event(
        *,
        tenant_id: str | uuid.UUID,
        event: str,
        payload: dict[str, Any],
    ) -> list[str]:
        """Create pending delivery records and schedule async Celery delivery after commit."""
        endpoints = list(WebhookEndpoint.objects.filter(tenant_id=tenant_id, is_active=True))
        delivery_ids: list[str] = []
        for ep in endpoints:
            if ep.events and event not in ep.events and "*" not in ep.events:
                continue
            delivery = WebhookDelivery.objects.create(
                tenant_id=tenant_id,
                endpoint=ep,
                event=event,
                payload=payload,
                status=DeliveryStatus.PENDING,
            )
            delivery_ids.append(str(delivery.id))

        if delivery_ids:
            from apps.webhooks.tasks import deliver_webhook

            tid = str(tenant_id)
            transaction.on_commit(
                lambda: [
                    deliver_webhook.delay(delivery_id=did, tenant_id=tid) for did in delivery_ids
                ]
            )
        return delivery_ids

    @staticmethod
    def serialize_envelope(event: str, payload: dict[str, Any], delivery_id: str) -> bytes:
        envelope = {
            "id": delivery_id,
            "event": event,
            "data": payload,
        }
        return json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode("utf-8")
