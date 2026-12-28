"""JWT authentication middleware for Django Channels WebSocket connections."""

from __future__ import annotations

from urllib.parse import parse_qs

import jwt
from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser


@database_sync_to_async
def _resolve_user_and_claims(token: str):
    from apps.identity.models import User
    from apps.identity.services import AuthService
    from apps.tenancy.models import Membership

    try:
        claims = AuthService.decode_access_token(token)
    except jwt.InvalidTokenError:
        return AnonymousUser(), None

    if claims.get("token_type") != "user":
        return AnonymousUser(), None

    user_id = claims.get("sub")
    if not user_id:
        return AnonymousUser(), None

    user = User.objects.filter(id=user_id, is_active=True).first()
    if user is None:
        return AnonymousUser(), None

    tenant_id = claims.get("tenant_id")
    if not tenant_id:
        return AnonymousUser(), None

    has_membership = Membership.objects.filter(
        user=user, tenant_id=tenant_id, is_active=True
    ).exists()
    if not has_membership:
        return AnonymousUser(), None

    return user, claims


def _extract_token(scope: dict) -> str | None:
    headers = dict(scope.get("headers", []))
    auth_header = headers.get(b"authorization", b"").decode("utf-8")
    if auth_header.lower().startswith("bearer "):
        return auth_header.split(" ", 1)[1].strip()

    query_string = scope.get("query_string", b"").decode("utf-8")
    params = parse_qs(query_string)
    tokens = params.get("token")
    if tokens:
        return tokens[0]
    return None


class JWTAuthMiddleware(BaseMiddleware):
    """Populates scope['user'] and scope['jwt_claims'] from Bearer header or ?token= query param."""

    async def __call__(self, scope, receive, send):
        token = _extract_token(scope)
        if token:
            user, claims = await _resolve_user_and_claims(token)
            scope["user"] = user
            scope["jwt_claims"] = claims
        else:
            scope["user"] = AnonymousUser()
            scope["jwt_claims"] = None
        return await super().__call__(scope, receive, send)
