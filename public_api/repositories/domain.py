"""Async SQLAlchemy 2 repositories for Projects, Tasks, and Comments."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.models.shared import AuditLog, Comment, Project, Task


def _parse_cursor_value(field: str, raw_val: str):
    if field in ("created_at", "updated_at"):
        return datetime.fromisoformat(raw_val)
    return raw_val


def _apply_keyset(
    stmt, model, field: str, descending: bool, cursor_val: str | None, cursor_id: str | None
):
    col = getattr(model, field)
    id_col = model.id
    if cursor_val is not None and cursor_id is not None:
        parsed_val = _parse_cursor_value(field, cursor_val)
        parsed_id = uuid.UUID(cursor_id)
        if descending:
            stmt = stmt.where(or_(col < parsed_val, and_(col == parsed_val, id_col < parsed_id)))
        else:
            stmt = stmt.where(or_(col > parsed_val, and_(col == parsed_val, id_col > parsed_id)))
    if descending:
        return stmt.order_by(col.desc(), id_col.desc())
    return stmt.order_by(col.asc(), id_col.asc())


class ProjectRepository:
    @staticmethod
    async def list_projects(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        status_filter: str | None,
        search: str | None,
        sort_field: str,
        descending: bool,
        cursor_val: str | None,
        cursor_id: str | None,
        limit: int,
    ) -> list[Project]:
        stmt = select(Project).where(Project.tenant_id == tenant_id)
        if status_filter:
            stmt = stmt.where(Project.status == status_filter)
        if search:
            stmt = stmt.where(Project.name.ilike(f"%{search}%"))
        stmt = _apply_keyset(stmt, Project, sort_field, descending, cursor_val, cursor_id)
        stmt = stmt.limit(limit + 1)
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_by_id(
        session: AsyncSession, tenant_id: uuid.UUID, project_id: uuid.UUID
    ) -> Project | None:
        stmt = select(Project).where(Project.tenant_id == tenant_id, Project.id == project_id)
        return (await session.execute(stmt)).scalar_one_or_none()


class TaskRepository:
    @staticmethod
    async def list_tasks(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        project_id: uuid.UUID | None,
        status_filter: str | None,
        priority: str | None,
        assignee_id: uuid.UUID | None,
        sort_field: str,
        descending: bool,
        cursor_val: str | None,
        cursor_id: str | None,
        limit: int,
    ) -> list[Task]:
        stmt = select(Task).where(Task.tenant_id == tenant_id)
        if project_id:
            stmt = stmt.where(Task.project_id == project_id)
        if status_filter:
            stmt = stmt.where(Task.status == status_filter)
        if priority:
            stmt = stmt.where(Task.priority == priority)
        if assignee_id:
            stmt = stmt.where(Task.assignee_id == assignee_id)
        stmt = _apply_keyset(stmt, Task, sort_field, descending, cursor_val, cursor_id)
        stmt = stmt.limit(limit + 1)
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_by_id(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> Task | None:
        stmt = select(Task).where(Task.tenant_id == tenant_id, Task.id == task_id)
        return (await session.execute(stmt)).scalar_one_or_none()


class CommentRepository:
    @staticmethod
    async def list_comments(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID | None,
        sort_field: str,
        descending: bool,
        cursor_val: str | None,
        cursor_id: str | None,
        limit: int,
    ) -> list[Comment]:
        stmt = select(Comment).where(Comment.tenant_id == tenant_id)
        if task_id:
            stmt = stmt.where(Comment.task_id == task_id)
        stmt = _apply_keyset(stmt, Comment, sort_field, descending, cursor_val, cursor_id)
        stmt = stmt.limit(limit + 1)
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_by_id(
        session: AsyncSession, tenant_id: uuid.UUID, comment_id: uuid.UUID
    ) -> Comment | None:
        stmt = select(Comment).where(Comment.tenant_id == tenant_id, Comment.id == comment_id)
        return (await session.execute(stmt)).scalar_one_or_none()


async def record_audit_log(
    session: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    metadata: dict | None = None,
) -> None:
    now = datetime.now(UTC)
    session.add(
        AuditLog(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            metadata_=metadata or {},
            created_at=now,
            updated_at=now,
        )
    )
