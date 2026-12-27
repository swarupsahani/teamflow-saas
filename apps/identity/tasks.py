"""Celery Beat cleanup task for expired/revoked refresh tokens."""

from __future__ import annotations

import structlog
from celery import shared_task
from django.utils import timezone

from apps.identity.models import RefreshToken

logger = structlog.get_logger(__name__)


@shared_task(queue="default")
def cleanup_expired_refresh_tokens() -> dict[str, int]:
    deleted, _ = RefreshToken.objects.filter(expires_at__lt=timezone.now()).delete()
    logger.info("expired_refresh_tokens_cleaned", deleted=deleted)
    return {"deleted": deleted}
