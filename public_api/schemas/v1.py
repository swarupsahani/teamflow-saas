"""Pydantic v2 request and response schemas for Public API v1."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PaginationMeta(BaseModel):
    next_cursor: str | None = None
    has_more: bool = False


class OAuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int
    scope: str


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=5000)
    status: Literal["active", "archived", "completed"] = "active"


class ProjectPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=5000)
    status: Literal["active", "archived", "completed"] | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    status: str
    created_by_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ProjectListOut(BaseModel):
    data: list[ProjectOut]
    pagination: PaginationMeta


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)
    assignee_id: uuid.UUID | None = None
    status: Literal["open", "in_progress", "done"] = "open"
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    due_date: date | None = None


class TaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=5000)
    assignee_id: uuid.UUID | None = None
    status: Literal["open", "in_progress", "done"] | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    due_date: date | None = None


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    description: str
    assignee_id: uuid.UUID | None
    created_by_id: uuid.UUID | None
    status: str
    priority: str
    due_date: date | None
    created_at: datetime
    updated_at: datetime


class TaskListOut(BaseModel):
    data: list[TaskOut]
    pagination: PaginationMeta


class CommentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: uuid.UUID
    content: str = Field(min_length=1, max_length=4000)


class CommentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(min_length=1, max_length=4000)


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    task_id: uuid.UUID
    author_id: uuid.UUID | None
    content: str
    created_at: datetime
    updated_at: datetime


class CommentListOut(BaseModel):
    data: list[CommentOut]
    pagination: PaginationMeta
