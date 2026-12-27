"""RS256 JWT verification via Django JWKS (with rotation refresh) & scope enforcement."""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from public_api.config import get_settings

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthPrincipal:
    subject: str
    tenant_id: uuid.UUID
    role: str
    scopes: frozenset[str]
    token_type: str
    plan: str = "free"

    @property
    def is_user(self) -> bool:
        return self.token_type == "user"

    @property
    def user_uuid(self) -> uuid.UUID | None:
        if not self.is_user:
            return None
        try:
            return uuid.UUID(self.subject)
        except ValueError:
            return None


class JWKSCache:
    """TTL-cached JWKS fetcher that refreshes immediately when an unknown `kid` is presented."""

    def __init__(self) -> None:
        self._keys: dict[str, dict[str, Any]] = {}
        self._fetched_at: float = 0.0

    async def _refresh(self) -> None:
        settings = get_settings()
        async with httpx.AsyncClient(timeout=3.0) as client:
            resp = await client.get(settings.jwks_url)
            resp.raise_for_status()
            payload = resp.json()
        self._keys = {k["kid"]: k for k in payload.get("keys", []) if "kid" in k}
        self._fetched_at = time.monotonic()

    async def get_jwk(self, kid: str) -> dict[str, Any] | None:
        settings = get_settings()
        stale = (time.monotonic() - self._fetched_at) > settings.jwks_cache_ttl_seconds
        if stale or kid not in self._keys:
            await self._refresh()
        return self._keys.get(kid)


jwks_cache = JWKSCache()


async def decode_and_verify_jwt(token: str) -> dict[str, Any]:
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "invalid_token", "message": "Malformed JWT header."}},
        ) from exc

    kid = header.get("kid")
    if not kid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "invalid_token", "message": "Token is missing kid header."}},
        )

    try:
        jwk = await jwks_cache.get_jwk(kid)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": {"code": "jwks_unavailable", "message": "Signing key service unavailable."}
            },
        ) from exc

    if jwk is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {"code": "unknown_kid", "message": "Token signing key is not recognized."}
            },
        )

    try:
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(jwk)
        return jwt.decode(
            token,
            public_key,  # type: ignore[arg-type]
            algorithms=["RS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "token_expired", "message": "Access token has expired."}},
        ) from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": {"code": "invalid_token", "message": "Access token validation failed."}
            },
        ) from exc


async def get_current_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> AuthPrincipal:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "unauthorized", "message": "Bearer access token required."}},
        )
    claims = await decode_and_verify_jwt(credentials.credentials)
    try:
        tenant_id = uuid.UUID(str(claims["tenant_id"]))
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"error": {"code": "invalid_tenant", "message": "Token lacks valid tenant_id."}},
        ) from exc

    principal = AuthPrincipal(
        subject=str(claims.get("sub", "")),
        tenant_id=tenant_id,
        role=str(claims.get("role", "read-only")),
        scopes=frozenset(claims.get("scopes", [])),
        token_type=str(claims.get("token_type", "user")),
        plan=str(claims.get("plan", "free")),
    )
    request.state.tenant_id = str(tenant_id)
    return principal


def require_scope(scope: str):
    """Dependency enforcing OAuth2 scope (or owner/admin equivalent permission) per route."""

    async def _checker(principal: AuthPrincipal = Depends(get_current_principal)) -> AuthPrincipal:
        if scope not in principal.scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "error": {
                        "code": "insufficient_scope",
                        "message": f"Required scope '{scope}' is missing.",
                    }
                },
            )
        return principal

    return _checker
