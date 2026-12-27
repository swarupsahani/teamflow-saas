"""Tenant-scoped Redis dashboard cache with post-commit invalidation & stampede protection."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from typing import Any

import redis
import structlog
from django.conf import settings
from django.db import transaction
from prometheus_client import Counter

logger = structlog.get_logger(__name__)

CACHE_HITS = Counter(
    "teamflow_cache_hits_total",
    "Total tenant dashboard cache hits",
    ["cache_name"],
)
CACHE_MISSES = Counter(
    "teamflow_cache_misses_total",
    "Total tenant dashboard cache misses",
    ["cache_name"],
)
CACHE_STAMPEDE_WAITS = Counter(
    "teamflow_cache_stampede_waits_total",
    "Requests that waited on a single-flight cache lock",
    ["cache_name"],
)

# Safe lock release: delete only if the lock token matches ours.
_RELEASE_LOCK_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
else
    return 0
end
"""


def dashboard_cache_key(tenant_id: str | uuid.UUID) -> str:
    return f"tenant:{tenant_id}:dashboard:v1"


def _lock_key(cache_key: str) -> str:
    return f"lock:{cache_key}"


def _get_redis_client() -> redis.Redis | None:
    try:
        return redis.Redis.from_url(settings.REDIS_URL, decode_responses=True, socket_timeout=1.5)
    except Exception:
        return None


class TenantDashboardCacheService:
    """Single-flight protected Redis cache for tenant dashboard statistics."""

    TTL_SECONDS = 60
    LOCK_TTL_SECONDS = 5
    MAX_WAIT_ATTEMPTS = 10
    WAIT_SLEEP_SECONDS = 0.05

    @classmethod
    def get_or_compute(
        cls,
        tenant_id: str | uuid.UUID,
        loader: Callable[[], dict[str, Any]],
    ) -> tuple[dict[str, Any], bool]:
        """Return `(stats, cache_hit)` using single-flight locking to prevent stampedes."""
        key = dashboard_cache_key(tenant_id)
        client = _get_redis_client()

        if client is not None:
            try:
                cached = client.get(key)
                if cached is not None:
                    CACHE_HITS.labels(cache_name="dashboard").inc()
                    return json.loads(cached), True
            except Exception:
                logger.warning("cache_read_failed", key=key)

        CACHE_MISSES.labels(cache_name="dashboard").inc()

        if client is None:
            return loader(), False

        lock_token = str(uuid.uuid4())
        lock_k = _lock_key(key)

        try:
            acquired = client.set(lock_k, lock_token, nx=True, ex=cls.LOCK_TTL_SECONDS)
            if acquired:
                try:
                    data = loader()
                    client.setex(key, cls.TTL_SECONDS, json.dumps(data, default=str))
                    return data, False
                finally:
                    try:
                        client.eval(_RELEASE_LOCK_LUA, 1, lock_k, lock_token)
                    except Exception:
                        logger.warning("cache_lock_release_failed", key=lock_k)

            # Another request is recomputing — wait briefly for populated value.
            CACHE_STAMPEDE_WAITS.labels(cache_name="dashboard").inc()
            for _ in range(cls.MAX_WAIT_ATTEMPTS):
                time.sleep(cls.WAIT_SLEEP_SECONDS)
                cached = client.get(key)
                if cached is not None:
                    CACHE_HITS.labels(cache_name="dashboard").inc()
                    return json.loads(cached), True

            # Fallback compute if lock holder timed out
            data = loader()
            client.setex(key, cls.TTL_SECONDS, json.dumps(data, default=str))
            return data, False
        except Exception:
            logger.warning("cache_stampede_fallback", key=key)
            return loader(), False

    @classmethod
    def invalidate(cls, tenant_id: str | uuid.UUID) -> None:
        key = dashboard_cache_key(tenant_id)
        client = _get_redis_client()
        if client is None:
            return
        try:
            client.delete(key)
        except Exception:
            logger.warning("cache_invalidation_failed", key=key)

    @classmethod
    def invalidate_on_commit(cls, tenant_id: str | uuid.UUID) -> None:
        """Schedule cache invalidation ONLY after the current DB transaction commits."""
        tid = str(tenant_id)
        transaction.on_commit(lambda: cls.invalidate(tid))
