"""Atomic Redis per-tenant rate limiter returning HTTP 429 with Retry-After."""

from __future__ import annotations

import time
import uuid

import redis.asyncio as aioredis
from fastapi import HTTPException, status
from prometheus_client import Counter

from public_api.config import get_settings

RATE_LIMIT_BLOCKS = Counter(
    "teamflow_rate_limit_blocks_total",
    "Requests rejected with HTTP 429 by per-tenant rate limiter",
    ["plan"],
)

_FIXED_WINDOW_LUA = """
local current = redis.call("INCR", KEYS[1])
if current == 1 then
    redis.call("EXPIRE", KEYS[1], ARGV[1])
end
local ttl = redis.call("TTL", KEYS[1])
return {current, ttl}
"""

_redis_client: aioredis.Redis | None = None


def get_redis_client() -> aioredis.Redis:
    global _redis_client
    if _redis_client is None:
        settings = get_settings()
        _redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def enforce_tenant_rate_limit(tenant_id: uuid.UUID, plan: str = "free") -> None:
    """Enforce plan-based per-minute request limit for `tenant_id`."""
    settings = get_settings()
    limit = settings.plan_limit_per_minute(plan)
    window_seconds = 60
    bucket = int(time.time()) // window_seconds
    key = f"ratelimit:{tenant_id}:{bucket}"

    try:
        client = get_redis_client()
        count, ttl = await client.eval(_FIXED_WINDOW_LUA, 1, key, window_seconds)
        if int(count) > limit:
            retry_after = max(1, int(ttl))
            RATE_LIMIT_BLOCKS.labels(plan=plan).inc()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": {
                        "code": "rate_limit_exceeded",
                        "message": f"Plan limit ({limit} req/min) exceeded.",
                    }
                },
                headers={"Retry-After": str(retry_after)},
            )
    except HTTPException:
        raise
    except Exception:
        # Fail-open on transient Redis outage to avoid taking down the public API
        return
