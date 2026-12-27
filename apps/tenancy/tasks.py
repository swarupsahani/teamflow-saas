"""Celery tasks for workspace onboarding emails and Beat periodic cleanups."""

from __future__ import annotations

from datetime import timedelta

import structlog
from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.db import connection
from django.utils import timezone

from apps.tenancy.repositories import InvitationRepository

logger = structlog.get_logger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=30, queue="default")
def send_welcome_email(
    self,
    *,
    tenant_id: str,
    email: str,
    full_name: str,
    workspace_name: str,
) -> dict[str, str]:
    try:
        send_mail(
            subject=f"Welcome to {workspace_name} on TeamFlow SaaS",
            message=(
                f"Hi {full_name},\n\n"
                f"Your workspace '{workspace_name}' is ready. "
                "Start creating projects, tasks, and inviting your team."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
        logger.info("welcome_email_sent", tenant_id=tenant_id)
        return {"status": "sent", "tenant_id": tenant_id}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=2**self.request.retries * 10) from exc


@shared_task(bind=True, max_retries=3, default_retry_delay=30, queue="default")
def send_invitation_email(
    self,
    *,
    tenant_id: str,
    email: str,
    role_name: str,
    invite_token: str,
) -> dict[str, str]:
    try:
        send_mail(
            subject="You're invited to join a TeamFlow workspace",
            message=(
                f"You have been invited as '{role_name}'.\n"
                f"Use the invitation token in POST /api/invitations/accept/: {invite_token}"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            fail_silently=False,
        )
        logger.info("invitation_email_sent", tenant_id=tenant_id, role=role_name)
        return {"status": "sent", "tenant_id": tenant_id}
    except Exception as exc:
        raise self.retry(exc=exc, countdown=2**self.request.retries * 10) from exc


@shared_task(queue="default")
def cleanup_expired_invitations() -> dict[str, int]:
    """Periodic Beat task marking stale pending invitations as expired."""
    expired = InvitationRepository.expire_stale()
    logger.info("expired_invitations_cleaned", count=expired)
    return {"expired": expired}


@shared_task(queue="default")
def cleanup_old_idempotency_records(retention_days: int = 7) -> dict[str, int]:
    """Periodic Beat task purging old FastAPI-owned idempotency records."""
    cutoff = timezone.now() - timedelta(days=retention_days)
    deleted = 0
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT FROM information_schema.tables
                    WHERE table_schema = 'public' AND table_name = 'api_idempotency_records'
                )
                """
            )
            exists = cursor.fetchone()[0]
            if exists:
                cursor.execute(
                    "DELETE FROM api_idempotency_records WHERE created_at < %s",
                    [cutoff],
                )
                deleted = cursor.rowcount
    logger.info("idempotency_records_cleaned", deleted=deleted, retention_days=retention_days)
    return {"deleted": deleted}
