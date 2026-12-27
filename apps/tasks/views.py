from __future__ import annotations

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tasks.models import Task, TaskPriority, TaskStatus
from apps.tasks.services import TaskService
from apps.tenancy.permissions import get_auth_context, require_permission


class TaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = [
            "id",
            "project_id",
            "title",
            "description",
            "assignee_id",
            "created_by_id",
            "status",
            "priority",
            "due_date",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_by_id", "created_at", "updated_at"]


class TaskWriteSerializer(serializers.Serializer):
    project_id = serializers.UUIDField()
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    assignee_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    status = serializers.ChoiceField(choices=TaskStatus.choices, default=TaskStatus.OPEN)
    priority = serializers.ChoiceField(choices=TaskPriority.choices, default=TaskPriority.MEDIUM)
    due_date = serializers.DateField(required=False, allow_null=True, default=None)


class TaskPatchSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    assignee_id = serializers.UUIDField(required=False, allow_null=True)
    status = serializers.ChoiceField(choices=TaskStatus.choices, required=False)
    priority = serializers.ChoiceField(choices=TaskPriority.choices, required=False)
    due_date = serializers.DateField(required=False, allow_null=True)


class TaskListCreateView(APIView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [require_permission("tasks:write")()]
        return [require_permission("tasks:read")()]

    @extend_schema(responses=TaskSerializer(many=True), tags=["Tasks"])
    def get(self, request: Request) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        rows, next_cursor, has_more = TaskService.list_tasks(
            tenant_id=tenant_id,
            project_id=request.query_params.get("project_id"),
            status_filter=request.query_params.get("status"),
            priority=request.query_params.get("priority"),
            assignee_id=request.query_params.get("assignee_id"),
            sort=request.query_params.get("sort"),
            cursor=request.query_params.get("cursor"),
            limit=int(request.query_params.get("limit", 20)),
        )
        return Response(
            {
                "data": TaskSerializer(rows, many=True).data,
                "pagination": {"next_cursor": next_cursor, "has_more": has_more},
            }
        )

    @extend_schema(request=TaskWriteSerializer, responses=TaskSerializer, tags=["Tasks"])
    def post(self, request: Request) -> Response:
        serializer = TaskWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tenant_id = get_auth_context(request)["tenant_id"]
        task = TaskService.create_task(
            tenant_id=tenant_id,
            actor=request.user,
            **serializer.validated_data,
        )
        return Response(TaskSerializer(task).data, status=status.HTTP_201_CREATED)


class TaskDetailView(APIView):
    def get_permissions(self):
        if self.request.method == "PATCH":
            return [require_permission("tasks:write")()]
        if self.request.method == "DELETE":
            return [require_permission("tasks:delete")()]
        return [require_permission("tasks:read")()]

    @extend_schema(responses=TaskSerializer, tags=["Tasks"])
    def get(self, request: Request, task_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        return Response(TaskSerializer(TaskService.get_task(tenant_id, task_id)).data)

    @extend_schema(request=TaskPatchSerializer, responses=TaskSerializer, tags=["Tasks"])
    def patch(self, request: Request, task_id: str) -> Response:
        serializer = TaskPatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ctx = get_auth_context(request)
        task = TaskService.update_task(
            tenant_id=ctx["tenant_id"],
            task_id=task_id,
            actor=request.user,
            actor_role=ctx["role"],
            updates=serializer.validated_data,
        )
        return Response(TaskSerializer(task).data)

    @extend_schema(tags=["Tasks"])
    def delete(self, request: Request, task_id: str) -> Response:
        tenant_id = get_auth_context(request)["tenant_id"]
        TaskService.delete_task(
            tenant_id=tenant_id,
            task_id=task_id,
            actor=request.user,
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
