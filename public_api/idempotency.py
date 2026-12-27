"""Atomic idempotency reservation for all Public API v1 create endpoints.

Behavior:
- Missing `Idempotency-Key` -> 400 Bad Request
- Same `(tenant_id, key)` + same SHA-256 payload -> replay stored response
- Same `(tenant_id, key)` + different payload -> 409 Conflict
- Concurrent in-flight request with same key -> 409 Conflict
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from fastapi import Header, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.models.owned import IdempotencyRecord


def compute_request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, separators=(",", ":"), sort_keys=True, default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(canonical).hexdigest()


def require_idempotency_key(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str:
    if not idempotency_key or not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "missing_idempotency_key",
                    "message": "The 'Idempotency-Key' header is required on create endpoints.",
                }
            },
        )
    key = idempotency_key.strip()
    if len(key) > 128:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "invalid_idempotency_key",
                    "message": "Idempotency-Key must be at most 128 characters.",
                }
            },
        )
    return key


async def reserve_or_replay(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    key: str,
    endpoint: str,
    request_hash: str,
) -> tuple[bool, int | None, dict[str, Any] | None]:
    """Atomically reserve an idempotency slot or return a previously stored response.

    Returns `(reserved, cached_status, cached_body)`.
    When `reserved` is True, caller must invoke `finalize_idempotency_record`.
    """
    stmt = (
        pg_insert(IdempotencyRecord)
        .values(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            idempotency_key=key,
            endpoint=endpoint,
            request_hash=request_hash,
        )
        .on_conflict_do_nothing(constraint="uniq_idempotency_tenant_key")
        .returning(IdempotencyRecord.id)
    )
    inserted_id = (await session.execute(stmt)).scalar_one_or_none()
    if inserted_id is not None:
        return True, None, None

    existing = (
        await session.execute(
            select(IdempotencyRecord).where(
                IdempotencyRecord.tenant_id == tenant_id,
                IdempotencyRecord.idempotency_key == key,
            )
        )
    ).scalar_one()

    if existing.request_hash != request_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "idempotency_payload_mismatch",
                    "message": "Idempotency-Key was already used with a different request payload.",
                }
            },
        )

    if existing.status_code is None or existing.response_body is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "idempotency_in_progress",
                    "message": "A request with this Idempotency-Key is currently being processed.",
                }
            },
        )

    return False, existing.status_code, existing.response_body


async def finalize_idempotency_record(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    key: str,
    status_code: int,
    response_body: dict[str, Any],
) -> None:
    await session.execute(
        update(IdempotencyRecord)
        .where(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.idempotency_key == key,
        )
        .values(status_code=status_code, response_body=response_body)
    )
