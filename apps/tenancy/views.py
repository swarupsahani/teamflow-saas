"""Thin DRF views delegating business logic to TenancyService."""

from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.services import AuthService
from apps.tenancy.permissions import get_auth_context, require_permission
from apps.tenancy.repositories import MembershipRepository, TenantRepository
from apps.tenancy.rls import tenant_db_context
from apps.tenancy.serializers import (
    InvitationAcceptSerializer,
    InvitationCreateSerializer,
    InvitationSerializer,
    MembershipSerializer,
    RoleChangeSerializer,
    TenantSerializer,
    TenantSignupSerializer,
)
from apps.tenancy.services import TenancyService


def _client_ip(request: Request) -> str | None:
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class TenantSignupView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=TenantSignupSerializer, tags=["Auth"])
    def post(self, request: Request) -> Response:
        serializer = TenantSignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant, user, membership = TenancyService.signup_tenant(
            company_name=serializer.validated_data["company_name"],
            slug=serializer.validated_data.get("slug") or None,
            email=serializer.validated_data["email"],
            full_name=serializer.validated_data["full_name"],
            password=serializer.validated_data["password"],
            plan=serializer.validated_data["plan"],
            ip_address=_client_ip(request),
        )
        tokens = AuthService.issue_token_pair(
            user=user,
            tenant=tenant,
            role_name=membership.role.name,
            scopes=membership.role.permissions,
        )
        return Response(
            {
                "tenant": TenantSerializer(tenant).data,
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "full_name": user.full_name,
                    "role": membership.role.name,
                },
                "tokens": tokens,
            },
            status=status.HTTP_201_CREATED,
        )


class CurrentTenantView(APIView):
    permission_classes = [require_permission("members:read")]

    @extend_schema(responses=TenantSerializer, tags=["Tenancy"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        tenant = TenantRepository.get_by_id(tenant_id)
        if tenant is None:
            return Response(
                {"error": {"code": "not_found", "message": "Tenant not found."}}, status=404
            )
        return Response(TenantSerializer(tenant).data)


class InvitationCreateView(APIView):
    permission_classes = [require_permission("members:invite")]

    @extend_schema(
        request=InvitationCreateSerializer, responses=InvitationSerializer, tags=["Invitations"]
    )
    def post(self, request: Request) -> Response:
        serializer = InvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        invitation, _raw_token = TenancyService.invite_member(
            tenant_id=tenant_id,
            actor=request.user,
            email=serializer.validated_data["email"],
            role_name=serializer.validated_data["role"],
            ip_address=_client_ip(request),
        )
        return Response(InvitationSerializer(invitation).data, status=status.HTTP_201_CREATED)


class InvitationAcceptView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=InvitationAcceptSerializer, tags=["Invitations"])
    def post(self, request: Request) -> Response:
        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant, user, membership = TenancyService.accept_invitation(
            raw_token=serializer.validated_data["token"],
            full_name=serializer.validated_data["full_name"],
            password=serializer.validated_data["password"],
            ip_address=_client_ip(request),
        )
        tokens = AuthService.issue_token_pair(
            user=user,
            tenant=tenant,
            role_name=membership.role.name,
            scopes=membership.role.permissions,
        )
        return Response(
            {
                "tenant": TenantSerializer(tenant).data,
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "full_name": user.full_name,
                    "role": membership.role.name,
                },
                "tokens": tokens,
            },
            status=status.HTTP_200_OK,
        )


class MemberListView(APIView):
    permission_classes = [require_permission("members:read")]

    @extend_schema(responses=MembershipSerializer(many=True), tags=["Members"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        with tenant_db_context(tenant_id):
            members = list(MembershipRepository.list_for_tenant(tenant_id))
        return Response({"data": MembershipSerializer(members, many=True).data})


class MemberRoleUpdateView(APIView):
    permission_classes = [require_permission("members:manage_roles")]

    @extend_schema(request=RoleChangeSerializer, responses=MembershipSerializer, tags=["Members"])
    def patch(self, request: Request, membership_id: str) -> Response:
        serializer = RoleChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        membership = TenancyService.change_member_role(
            tenant_id=tenant_id,
            actor=request.user,
            membership_id=membership_id,
            new_role_name=serializer.validated_data["role"],
            ip_address=_client_ip(request),
        )
        return Response(MembershipSerializer(membership).data)


class DashboardStatsView(APIView):
    permission_classes = [require_permission("dashboard:read")]

    @extend_schema(tags=["Dashboard"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        stats, cache_hit = TenancyService.get_dashboard_stats(tenant_id)
        response = Response(stats)
        response["X-Cache"] = "HIT" if cache_hit else "MISS"
        return response
