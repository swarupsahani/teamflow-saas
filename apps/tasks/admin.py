from __future__ import annotations

from django.contrib import admin

from apps.tasks.models import Task


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ("title", "project", "tenant", "assignee", "status", "priority")
    list_filter = ("status", "priority")
    search_fields = ("title",)
