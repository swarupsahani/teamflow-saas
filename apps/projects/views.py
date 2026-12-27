from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.projects.models import Project, ProjectStatus
from apps.projects.services import ProjectService
from apps.tenancy.permissions import get_auth_context, require_permission


class ProjectSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = [
            "id",
            "name",
            "description",
            "status",
            "created_by_id",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by_id", "created_at", "updated_at"]


class ProjectWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    status = serializers.ChoiceField(choices=ProjectStatus.choices, default=ProjectStatus.ACTIVE)


class ProjectPatchSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=ProjectStatus.choices, required=False)


class ProjectListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [require_permission("projects:write")()]
        return [require_permission("projects:read")()]

    @extend_schema(responses=ProjectSerializer(many=True), tags=["Projects"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        rows, next_cursor, has_more = ProjectService.list_projects(
            tenant_id=tenant_id,
            status_filter=request.query_params.get("status"),
            search=request.query_params.get("search"),
            sort=request.query_params.get("sort"),
            cursor=request.query_params.get("cursor"),
            limit=int(request.query_params.get("limit", 20)),
        )
        return Response(
            {
                "data": ProjectSerializer(rows, many=True).data,
                "pagination": {"next_cursor": next_cursor, "has_more": has_more},
            }
        )

    @extend_schema(request=ProjectWriteSerializer, responses=ProjectSerializer, tags=["Projects"])
    def post(self, request: Request) -> Response:
        serializer = ProjectWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        project = ProjectService.create_project(
            tenant_id=tenant_id,
            actor=request.user,
            name=serializer.validated_data["name"],
            description=serializer.validated_data["description"],
            status=serializer.validated_data["status"],
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(ProjectSerializer(project).data, status=status.HTTP_201_CREATED)


class ProjectDetailView(APIView):
    def get_permissions(self):
        if self.request.method == "PATCH":
            return [require_permission("projects:write")()]
        if self.request.method == "DELETE":
            return [require_permission("projects:delete")()]
        return [require_permission("projects:read")()]

    @extend_schema(responses=ProjectSerializer, tags=["Projects"])
    def get(self, request: Request, project_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        return Response(ProjectSerializer(ProjectService.get_project(tenant_id, project_id)).data)

    @extend_schema(request=ProjectPatchSerializer, responses=ProjectSerializer, tags=["Projects"])
    def patch(self, request: Request, project_id: str) -> Response:
        serializer = ProjectPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        project = ProjectService.update_project(
            tenant_id=tenant_id,
            project_id=project_id,
            actor=request.user,
            updates=serializer.validated_data,
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(ProjectSerializer(project).data)

    @extend_schema(tags=["Projects"])
    def delete(self, request: Request, project_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        ProjectService.delete_project(
            tenant_id=tenant_id,
            project_id=project_id,
            actor=request.user,
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
