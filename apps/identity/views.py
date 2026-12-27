"""DRF views for login, token refresh, logout, JWKS, and OAuth2 client creation."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.models import OAuthClient
from apps.identity.serializers import (
    LoginSerializer,
    LogoutSerializer,
    OAuthClientCreateSerializer,
    OAuthClientSerializer,
    RefreshSerializer,
)
from apps.identity.services import AuthService, SigningKeyService
from apps.tenancy.permissions import get_auth_context, require_permission
from apps.tenancy.rls import tenant_db_context


def _client_ip(request: Request) -> str | None:
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=LoginSerializer, tags=["Auth"])
    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user, tenant, membership, tokens = AuthService.login(
            email=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
            tenant_slug=serializer.validated_data.get("tenant_slug") or None,
            ip_address=_client_ip(request),
        )
        return Response(
            {
                "tenant": {
                    "id": str(tenant.id),
                    "name": tenant.name,
                    "slug": tenant.slug,
                    "plan": tenant.plan,
                },
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "full_name": user.full_name,
                    "role": membership.role.name,
                },
                "tokens": tokens,
            }
        )


class RefreshView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=RefreshSerializer, tags=["Auth"])
    def post(self, request: Request) -> Response:
        serializer = RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tokens = AuthService.refresh(raw_refresh_token=serializer.validated_data["refresh_token"])
        return Response({"tokens": tokens})


class LogoutView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=LogoutSerializer, tags=["Auth"])
    def post(self, request: Request) -> Response:
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ctx = get_auth_context(request)
        actor = request.user if request.user and request.user.is_authenticated else None
        AuthService.logout(
            raw_refresh_token=serializer.validated_data["refresh_token"],
            actor=actor,  # type: ignore[arg-type]
            tenant_id=ctx.get("tenant_id"),
            ip_address=_client_ip(request),
        )
        return Response({"status": "logged_out"})


class JWKSView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(tags=["Auth"])
    def get(self, request: Request) -> Response:
        return Response(SigningKeyService.get_jwks())


class OAuthClientListCreateView(APIView):
    permission_classes = [require_permission("integrations:manage")]

    @extend_schema(responses=OAuthClientSerializer(many=True), tags=["Integrations"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        with tenant_db_context(tenant_id):
            clients = list(OAuthClient.objects.filter(tenant_id=tenant_id).order_by("-created_at"))
        return Response({"data": OAuthClientSerializer(clients, many=True).data})

    @extend_schema(request=OAuthClientCreateSerializer, tags=["Integrations"])
    def post(self, request: Request) -> Response:
        serializer = OAuthClientCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        client, raw_secret = AuthService.create_oauth_client(
            tenant_id=tenant_id,
            actor=request.user,  # type: ignore[arg-type]
            name=serializer.validated_data["name"],
            scopes=serializer.validated_data["scopes"],
            ip_address=_client_ip(request),
        )
        data = OAuthClientSerializer(client).data
        # Raw secret is returned ONCE at creation time and never persisted or logged.
        data["client_secret"] = raw_secret
        return Response(data, status=status.HTTP_201_CREATED)
