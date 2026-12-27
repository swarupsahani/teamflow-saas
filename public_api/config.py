"""Pydantic v2 settings for the FastAPI Public API v1 service."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "TeamFlow SaaS — Public API v1"
    environment: str = "dev"
    debug: bool = False
    log_level: str = "INFO"
    log_json: bool = True

    # Database (connects via PgBouncer as restricted role teamflow_app)
    fastapi_database_url: str = (
        "postgresql+asyncpg://teamflow_app:local-dev-app-password-change-me@localhost:5432/teamflow"
    )
    fastapi_migration_database_url: str = (
        "postgresql://teamflow_admin:local-dev-admin-password-change-me@localhost:5432/teamflow"
    )
    fastapi_db_pool_size: int = 5
    fastapi_db_max_overflow: int = 5

    # Redis (per-tenant rate limits + request metrics)
    redis_url: str = "redis://localhost:6379/0"

    # Security / CORS
    cors_allowed_origins: str = "http://localhost:3000,http://localhost:8080,https://localhost"
    jwt_issuer: str = "https://teamflow.local"
    jwt_audience: str = "teamflow-api"
    jwt_access_ttl_seconds: int = 900
    jwks_url: str = "http://web:8000/api/auth/jwks/"
    jwks_cache_ttl_seconds: int = 300
    cursor_signing_secret: str = "local-dev-cursor-secret-change-me"

    # Rate limits per minute by tenant plan
    rate_limit_free_per_min: int = 60
    rate_limit_pro_per_min: int = 300
    rate_limit_business_per_min: int = 1000

    # Observability
    otel_enabled: bool = True
    otel_service_name: str = "teamflow-api"
    otel_exporter_otlp_endpoint: str = "http://otel-collector:4317"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_allowed_origins.split(",") if o.strip()]

    def plan_limit_per_minute(self, plan: str) -> int:
        return {
            "free": self.rate_limit_free_per_min,
            "pro": self.rate_limit_pro_per_min,
            "business": self.rate_limit_business_per_min,
        }.get(plan, self.rate_limit_free_per_min)


@lru_cache
def get_settings() -> Settings:
    return Settings()
