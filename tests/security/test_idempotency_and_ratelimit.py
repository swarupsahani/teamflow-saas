"""Security & reliability tests for FastAPI idempotency keys and Redis rate limiting."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException

from public_api.idempotency import compute_request_hash, require_idempotency_key
from public_api.rate_limit import enforce_tenant_rate_limit


def test_idempotency_key_missing_returns_400():
    with pytest.raises(HTTPException) as exc:
        require_idempotency_key(None)
    assert exc.value.status_code == 400


def test_request_hash_is_canonical():
    h1 = compute_request_hash({"b": 2, "a": 1})
    h2 = compute_request_hash({"a": 1, "b": 2})
    h3 = compute_request_hash({"a": 1, "b": 999})
    assert h1 == h2
    assert h1 != h3


@pytest.mark.asyncio
async def test_rate_limiter_returns_429_with_retry_after():
    fake_redis = AsyncMock()
    fake_redis.eval.return_value = (61, 42)
    with (
        patch("public_api.rate_limit.get_redis_client", return_value=fake_redis),
        pytest.raises(HTTPException) as exc,
    ):
        await enforce_tenant_rate_limit(uuid.uuid4(), plan="free")
    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "42"
