"""DRF RS256 JWT authentication backend validating tenant and user."""

from __future__ import annotations

from typing import Any

import jwt
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from apps.identity.models import User
from apps.identity.services import AuthService


class TenantJWTAuthentication(BaseAuthentication):
    keyword = b"Bearer"

    def authenticate(self, request: Request) -> tuple[User, dict[str, Any]] | None:
        auth_header = get_authorization_header(request).split()
        if not auth_header or auth_header[0].lower() != self.keyword.lower():
            return None
        if len(auth_header) != 2:
            raise AuthenticationFailed("Invalid Authorization header format.")

        raw_token = auth_header[1].decode("utf-8")
        try:
            claims = AuthService.decode_access_token(raw_token)
        except jwt.ExpiredSignatureError as exc:
            raise AuthenticationFailed("Access token has expired.") from exc
        except jwt.InvalidTokenError as exc:
            raise AuthenticationFailed(f"Invalid access token: {exc}") from exc

        if claims.get("token_type") != "user":
            raise AuthenticationFailed("This endpoint requires a user access token.")

        user = User.objects.filter(id=claims["sub"], is_active=True).first()
        if user is None:
            raise AuthenticationFailed("User account not found or inactive.")

        return user, claims

    def authenticate_header(self, request: Request) -> str:
        return "Bearer"
