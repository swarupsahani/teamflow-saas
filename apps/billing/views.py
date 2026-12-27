from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.models import BillingAccount, UsageRecord
from apps.tenancy.permissions import get_auth_context, require_permission
from apps.tenancy.rls import tenant_db_context


class BillingAccountSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillingAccount
        fields = ["id", "plan", "status", "billing_email", "updated_at"]
        read_only_fields = ["id", "updated_at"]


class UsageRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = UsageRecord
        fields = [
            "id",
            "date",
            "request_count",
            "project_count",
            "task_count",
            "comment_count",
            "active_members",
        ]
        read_only_fields = fields


class BillingDetailView(APIView):
    permission_classes = [require_permission("billing:read")]

    @extend_schema(responses=BillingAccountSerializer, tags=["Billing"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        with tenant_db_context(tenant_id):
            account = BillingAccount.objects.filter(tenant_id=tenant_id).first()
            usage = list(UsageRecord.objects.filter(tenant_id=tenant_id)[:30])
        return Response(
            {
                "account": BillingAccountSerializer(account).data if account else None,
                "usage": UsageRecordSerializer(usage, many=True).data,
            }
        )
