"""Base Django 5.2 LTS settings for TeamFlow SaaS."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from celery.schedules import crontab

from config.observability import configure_structlog

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _parse_database_url(url: str) -> dict[str, object]:
    parsed = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")) or "teamflow",
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "localhost",
        "PORT": str(parsed.port or 5432),
        # Disable server-side cursors & keep conn_max_age=0 behind PgBouncer transaction pooling
        "DISABLE_SERVER_SIDE_CURSORS": True,
        "CONN_MAX_AGE": int(os.getenv("DJANGO_DB_CONN_MAX_AGE", "0")),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "connect_timeout": 5,
        },
    }


def _env_list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = os.getenv(
    "DJANGO_SECRET_KEY",
    "insecure-local-dev-only-override-via-env-before-deploying-0123456789",
)
DEBUG = os.getenv("DJANGO_DEBUG", "false").lower() == "true"
ALLOWED_HOSTS = _env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,web,api,nginx")

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "channels",
]

LOCAL_APPS = [
    "apps.tenancy",
    "apps.identity",
    "apps.audit",
    "apps.projects",
    "apps.tasks",
    "apps.comments",
    "apps.billing",
    "apps.notifications",
    "apps.webhooks",
]

INSTALLED_APPS = [*DJANGO_APPS, *THIRD_PARTY_APPS, *LOCAL_APPS]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "apps.audit.middleware.RequestObservabilityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.tenancy.middleware.TenantContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

DEFAULT_DB_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://teamflow_app:local-dev-app-password-change-me@localhost:5432/teamflow",
)
DATABASES = {
    "default": _parse_database_url(DEFAULT_DB_URL),
}

AUTH_USER_MODEL = "identity.User"

# Argon2 first (OWASP recommendation)
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Redis cache
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
        "KEY_PREFIX": "teamflow",
        "TIMEOUT": 60,
    }
}

# Django Channels
CHANNEL_LAYER_REDIS_URL = os.getenv("CHANNEL_LAYER_REDIS_URL", "redis://localhost:6379/3")
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [CHANNEL_LAYER_REDIS_URL],
            "capacity": 1500,
            "expiry": 10,
        },
    }
}

# DRF configuration
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.identity.authentication.TenantJWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "EXCEPTION_HANDLER": "apps.tenancy.exceptions.teamflow_exception_handler",
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
    ],
    "DEFAULT_PAGINATION_CLASS": None,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "TeamFlow SaaS — Identity & Workspace API (Django/DRF)",
    "DESCRIPTION": (
        "Private control-plane API owning tenant lifecycle, identity, RBAC, invitations, "
        "audit logs, OAuth2 client management, dashboard stats, and webhook endpoints."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": "/api/",
}

# Strict CORS
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOWED_ORIGINS = _env_list(
    "CORS_ALLOWED_ORIGINS",
    "http://localhost:3000,http://localhost:8080,https://localhost",
)
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = [
    "authorization",
    "content-type",
    "x-request-id",
    "idempotency-key",
]

# JWT & OAuth2 settings (RS256)
JWT_ISSUER = os.getenv("JWT_ISSUER", "https://teamflow.local")
JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "teamflow-api")
JWT_ACCESS_TTL_SECONDS = int(os.getenv("JWT_ACCESS_TTL_SECONDS", "900"))
JWT_REFRESH_TTL_SECONDS = int(os.getenv("JWT_REFRESH_TTL_SECONDS", "604800"))
JWT_SIGNING_PRIVATE_KEY_B64 = os.getenv("JWT_SIGNING_PRIVATE_KEY_B64", "")

# Cursor HMAC secret
CURSOR_SIGNING_SECRET = os.getenv("CURSOR_SIGNING_SECRET", SECRET_KEY)

# Application DB role used by RLS migrations
APP_DB_USER = os.getenv("APP_DB_USER", "teamflow_app")
APP_DB_PASSWORD = os.getenv("APP_DB_PASSWORD", "local-dev-app-password-change-me")

# Celery (JSON-only serialization, explicit default & slow queues)
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", "redis://localhost:6379/1")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", "redis://localhost:6379/2")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_ENABLE_UTC = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ROUTES = {
    "apps.billing.tasks.aggregate_tenant_usage": {"queue": "slow"},
    "apps.billing.tasks.finalize_nightly_usage": {"queue": "slow"},
    "apps.billing.tasks.schedule_nightly_usage_aggregation": {"queue": "slow"},
    "apps.webhooks.tasks.deliver_webhook": {"queue": "slow"},
}
CELERY_BEAT_SCHEDULE = {
    "nightly-usage-aggregation-chord": {
        "task": "apps.billing.tasks.schedule_nightly_usage_aggregation",
        "schedule": crontab(hour=1, minute=15),
    },
    "cleanup-expired-refresh-tokens": {
        "task": "apps.identity.tasks.cleanup_expired_refresh_tokens",
        "schedule": crontab(minute=0),
    },
    "cleanup-expired-invitations": {
        "task": "apps.tenancy.tasks.cleanup_expired_invitations",
        "schedule": crontab(hour=2, minute=0),
    },
    "cleanup-old-idempotency-records": {
        "task": "apps.tenancy.tasks.cleanup_old_idempotency_records",
        "schedule": crontab(hour=3, minute=0),
    },
}

# Webhook SSRF controls
WEBHOOK_ALLOW_HTTP_IN_DEV = os.getenv("WEBHOOK_ALLOW_HTTP_IN_DEV", "false").lower() == "true"
WEBHOOK_TIMEOUT_SECONDS = float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "5"))
WEBHOOK_MAX_RESPONSE_BYTES = int(os.getenv("WEBHOOK_MAX_RESPONSE_BYTES", "65536"))

# Email backend (console in dev; swap via env for SMTP in prod)
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "noreply@teamflow.local")

# Logging via structlog
configure_structlog(
    service_name=os.getenv("OTEL_SERVICE_NAME", "teamflow-web"),
    json_logs=os.getenv("LOG_JSON", "true").lower() == "true",
)
