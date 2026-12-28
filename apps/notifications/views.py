from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.notifications.models import Notification
from apps.tenancy.permissions import HasTenantContext, get_auth_context
from apps.tenancy.rls import tenant_db_context


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ["id", "event", "message", "payload", "is_read", "created_at"]
        read_only_fields = fields


class NotificationListView(APIView):
    permission_classes = [HasTenantContext]

    @extend_schema(responses=NotificationSerializer(many=True), tags=["Notifications"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        user_id = request.user.pk
        if user_id is None:
            return Response(
                {"error": {"code": "unauthorized", "message": "Authentication required."}},
                status=401,
            )
        with tenant_db_context(tenant_id):
            rows = list(Notification.objects.filter(tenant_id=tenant_id, user_id=user_id)[:50])
        return Response({"data": NotificationSerializer(rows, many=True).data})


class NotificationMarkReadView(APIView):
    permission_classes = [HasTenantContext]

    @extend_schema(tags=["Notifications"])
    def post(self, request: Request, notification_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        user_id = request.user.pk
        if user_id is None:
            return Response(
                {"error": {"code": "unauthorized", "message": "Authentication required."}},
                status=401,
            )
        with tenant_db_context(tenant_id):
            updated = Notification.objects.filter(
                tenant_id=tenant_id, user_id=user_id, id=notification_id
            ).update(is_read=True)
        if not updated:
            return Response(
                {"error": {"code": "not_found", "message": "Notification not found."}}, status=404
            )
        return Response({"status": "read"})
