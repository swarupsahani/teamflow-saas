from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.models import AuditLog
from apps.tenancy.pagination import apply_keyset_pagination
from apps.tenancy.permissions import get_auth_context, require_permission
from apps.tenancy.rls import tenant_db_context


class AuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditLog
        fields = [
            "id",
            "actor_id",
            "action",
            "resource_type",
            "resource_id",
            "ip_address",
            "metadata",
            "created_at",
        ]
        read_only_fields = fields


class AuditLogListView(APIView):
    permission_classes = [require_permission("audit:read")]

    @extend_schema(responses=AuditLogSerializer(many=True), tags=["Audit"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        action_filter = request.query_params.get("action")
        with tenant_db_context(tenant_id):
            qs = AuditLog.objects.filter(tenant_id=tenant_id)
            if action_filter:
                qs = qs.filter(action=action_filter)
            rows, next_cursor, has_more = apply_keyset_pagination(
                qs,
                sort_param=request.query_params.get("sort"),
                allowed_sorts={"created_at", "action"},
                default_sort="-created_at",
                cursor=request.query_params.get("cursor"),
                limit=int(request.query_params.get("limit", 25)),
            )
        return Response(
            {
                "data": AuditLogSerializer(rows, many=True).data,
                "pagination": {"next_cursor": next_cursor, "has_more": has_more},
            }
        )
