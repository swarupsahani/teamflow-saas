from __future__ import annotations

from django.urls import path

from apps.tasks.views import TaskDetailView, TaskListCreateView

urlpatterns = [
    path("tasks/", TaskListCreateView.as_view(), name="task-list-create"),
    path("tasks/<uuid:task_id>/", TaskDetailView.as_view(), name="task-detail"),
]
