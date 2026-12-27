"""Test settings for pytest-django against real PostgreSQL (or overridden DATABASE_URL)."""

from __future__ import annotations

import os

from config.settings.base import *  # noqa: F403

DEBUG = False
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
]
CELERY_TASK_ALWAYS_EAGER = os.getenv("CELERY_TASK_ALWAYS_EAGER", "true").lower() == "true"
CELERY_TASK_EAGER_PROPAGATES = True

# In-memory channel layer for fast WebsocketCommunicator tests unless Redis is specified
if os.getenv("USE_REDIS_CHANNELS_IN_TESTS", "false").lower() != "true":
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        }
    }

# LocMem cache for unit tests when Redis is unavailable
if os.getenv("USE_REDIS_CACHE_IN_TESTS", "true").lower() != "true":
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        }
    }

# Allow HTTP webhook target only in dedicated unit test cases with explicit override
WEBHOOK_ALLOW_HTTP_IN_DEV = False
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
JWT_ACCESS_TTL_SECONDS = 900
JWT_REFRESH_TTL_SECONDS = 86400
