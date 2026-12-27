"""Audit logging service that sanitizes metadata before persisting or logging."""

from __future__ import annotations

import uuid
from typing import Any

import structlog

from apps.audit.models import AuditLog
from config.observability import redact_sensitive_fields

logger = structlog.get_logger(__name__)


class AuditService:
    @staticmethod
    def record(
        *,
        tenant_id: str | uuid.UUID,
        actor_id: str | uuid.UUID | None,
        action: str,
        resource_type: str = "",
        resource_id: str | uuid.UUID | None = "",
        ip_address: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> AuditLog:
        safe_metadata = redact_sensitive_fields(logger, "audit", dict(metadata or {}))
        entry = AuditLog.objects.create(
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id else "",
            ip_address=ip_address,
            metadata=safe_metadata,
        )
        logger.info(
            "audit_event",
            action=action,
            tenant_id=str(tenant_id),
            actor_id=str(actor_id) if actor_id else None,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id else "",
        )
        return entry
