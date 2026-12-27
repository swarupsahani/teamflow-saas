from __future__ import annotations

import uuid
from typing import Any

import structlog
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

from apps.notifications.models import Notification

logger = structlog.get_logger(__name__)


def tenant_group_name(tenant_id: str | uuid.UUID) -> str:
    return f"workspace_{tenant_id}"


class NotificationService:
    @staticmethod
    def create_notification(
        *,
        tenant_id: str | uuid.UUID,
        user_id: str | uuid.UUID,
        event: str,
        message: str,
        payload: dict[str, Any] | None = None,
    ) -> Notification:
        return Notification.objects.create(
            tenant_id=tenant_id,
            user_id=user_id,
            event=event,
            message=message,
            payload=payload or {},
        )

    @staticmethod
    def broadcast_event(
        *,
        tenant_id: str | uuid.UUID,
        event: str,
        data: dict[str, Any],
        on_commit: bool = True,
    ) -> None:
        """Broadcast a workspace event over Django Channels only after transaction commit."""
        group = tenant_group_name(tenant_id)
        message = {
            "type": "workspace.event",
            "event": event,
            "data": data,
        }

        def _send() -> None:
            try:
                channel_layer = get_channel_layer()
                if channel_layer is not None:
                    async_to_sync(channel_layer.group_send)(group, message)
            except Exception:
                logger.warning("ws_broadcast_failed", group=group, event=event)

        if on_commit:
            transaction.on_commit(_send)
        else:
            _send()
