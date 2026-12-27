from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.comments.models import Comment
from apps.comments.services import CommentService
from apps.tenancy.permissions import get_auth_context, require_permission


class CommentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Comment
        fields = ["id", "task_id", "author_id", "content", "created_at", "updated_at"]
        read_only_fields = ["id", "author_id", "created_at", "updated_at"]


class CommentCreateSerializer(serializers.Serializer):
    task_id = serializers.UUIDField()
    content = serializers.CharField(min_length=1, max_length=4000)


class CommentPatchSerializer(serializers.Serializer):
    content = serializers.CharField(min_length=1, max_length=4000)


class CommentListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [require_permission("comments:write")()]
        return [require_permission("comments:read")()]

    @extend_schema(responses=CommentSerializer(many=True), tags=["Comments"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        rows, next_cursor, has_more = CommentService.list_comments(
            tenant_id=tenant_id,
            task_id=request.query_params.get("task_id"),
            sort=request.query_params.get("sort"),
            cursor=request.query_params.get("cursor"),
            limit=int(request.query_params.get("limit", 20)),
        )
        return Response(
            {
                "data": CommentSerializer(rows, many=True).data,
                "pagination": {"next_cursor": next_cursor, "has_more": has_more},
            }
        )

    @extend_schema(request=CommentCreateSerializer, responses=CommentSerializer, tags=["Comments"])
    def post(self, request: Request) -> Response:
        serializer = CommentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        comment = CommentService.create_comment(
            tenant_id=tenant_id,
            actor=request.user,
            task_id=serializer.validated_data["task_id"],
            content=serializer.validated_data["content"],
        )
        return Response(CommentSerializer(comment).data, status=status.HTTP_201_CREATED)


class CommentDetailView(APIView):
    def get_permissions(self):
        if self.request.method == "PATCH":
            return [require_permission("comments:write")()]
        if self.request.method == "DELETE":
            return [require_permission("comments:delete")()]
        return [require_permission("comments:read")()]

    @extend_schema(responses=CommentSerializer, tags=["Comments"])
    def get(self, request: Request, comment_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        return Response(CommentSerializer(CommentService.get_comment(tenant_id, comment_id)).data)

    @extend_schema(request=CommentPatchSerializer, responses=CommentSerializer, tags=["Comments"])
    def patch(self, request: Request, comment_id: str) -> Response:
        serializer = CommentPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ctx = get_auth_context(request)
        comment = CommentService.update_comment(
            tenant_id=ctx["tenant_id"],
            comment_id=comment_id,
            actor=request.user,
            actor_role=ctx["role"],
            content=serializer.validated_data["content"],
        )
        return Response(CommentSerializer(comment).data)

    @extend_schema(tags=["Comments"])
    def delete(self, request: Request, comment_id: str) -> Response:
        ctx = get_auth_context(request)
        CommentService.delete_comment(
            tenant_id=ctx["tenant_id"],
            comment_id=comment_id,
            actor=request.user,
            actor_role=ctx["role"],
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
