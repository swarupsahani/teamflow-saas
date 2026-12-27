from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenancy.permissions import get_auth_context, require_permission
from apps.tenancy.rls import tenant_db_context
from apps.webhooks.models import WebhookEndpoint
from apps.webhooks.services import WebhookService


class WebhookEndpointSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookEndpoint
        fields = ["id", "url", "events", "is_active", "created_at"]
        read_only_fields = fields


class WebhookCreateSerializer(serializers.Serializer):
    url = serializers.URLField(max_length=500)
    events = serializers.ListField(
        child=serializers.CharField(max_length=80),
        default=list,
    )


class WebhookListCreateView(APIView):
    permission_classes = [require_permission("webhooks:manage")]

    @extend_schema(responses=WebhookEndpointSerializer(many=True), tags=["Webhooks"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        with tenant_db_context(tenant_id):
            endpoints = list(
                WebhookEndpoint.objects.filter(tenant_id=tenant_id).order_by("-created_at")
            )
        return Response({"data": WebhookEndpointSerializer(endpoints, many=True).data})

    @extend_schema(request=WebhookCreateSerializer, tags=["Webhooks"])
    def post(self, request: Request) -> Response:
        serializer = WebhookCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        endpoint = WebhookService.create_endpoint(
            tenant_id=tenant_id,
            actor=request.user,
            url=serializer.validated_data["url"],
            events=serializer.validated_data["events"] or ["*"],
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        data = WebhookEndpointSerializer(endpoint).data
        # Return signing secret once on creation
        data["secret"] = endpoint.secret
        return Response(data, status=status.HTTP_201_CREATED)


class WebhookDeleteView(APIView):
    permission_classes = [require_permission("webhooks:manage")]

    @extend_schema(tags=["Webhooks"])
    def delete(self, request: Request, endpoint_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        WebhookService.delete_endpoint(
            tenant_id=tenant_id,
            endpoint_id=endpoint_id,
            actor=request.user,
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
