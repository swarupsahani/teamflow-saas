"""Service layer for FastAPI Public API v1 (Projects, Tasks, Comments, OAuth2)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.config import get_settings
from public_api.database import tenant_transaction
from public_api.idempotency import (
    compute_request_hash,
    finalize_idempotency_record,
    reserve_or_replay,
)
from public_api.models.shared import Comment, OAuthClient, Project, SigningKey, Task, Tenant
from public_api.pagination import decode_cursor, encode_cursor, parse_sort
from public_api.repositories.domain import (
    CommentRepository,
    ProjectRepository,
    TaskRepository,
    record_audit_log,
)
from public_api.schemas.v1 import (
    CommentCreate,
    CommentOut,
    CommentPatch,
    ProjectCreate,
    ProjectOut,
    ProjectPatch,
    TaskCreate,
    TaskOut,
    TaskPatch,
)
from public_api.security import AuthPrincipal

_argon2 = PasswordHasher()

PROJECT_SORTS = {"created_at", "updated_at", "name", "status"}
TASK_SORTS = {"created_at", "updated_at", "title", "status", "priority", "due_date"}
COMMENT_SORTS = {"created_at", "updated_at"}


async def issue_oauth_token(
    session: AsyncSession,
    *,
    client_id: str,
    client_secret: str,
    scope: str | None = None,
) -> dict[str, Any]:
    """OAuth2 client-credentials flow validating Argon2 hash and issuing RS256 JWT."""
    settings = get_settings()
    async with session.begin():
        # Use SECURITY DEFINER helper so restricted role (`teamflow_app`) can authenticate
        # an OAuth client before app.tenant_id is known, without bypassing RLS elsewhere.
        client_row = None
        try:
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT id, tenant_id, client_id, secret_hash, scopes, is_active FROM resolve_oauth_client(:cid)"
                        ),
                        {"cid": client_id},
                    )
                )
                .mappings()
                .first()
            )
            if row is not None:
                client_row = dict(row)
        except Exception:
            orm_client = (
                await session.execute(
                    select(OAuthClient).where(
                        OAuthClient.client_id == client_id,
                        OAuthClient.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if orm_client is not None:
                client_row = {
                    "id": orm_client.id,
                    "tenant_id": orm_client.tenant_id,
                    "client_id": orm_client.client_id,
                    "secret_hash": orm_client.secret_hash,
                    "scopes": orm_client.scopes,
                    "is_active": orm_client.is_active,
                }

        if client_row is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error": {"code": "invalid_client", "message": "Invalid client credentials."}
                },
            )
        try:
            _argon2.verify(client_row["secret_hash"], client_secret)
        except VerifyMismatchError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error": {"code": "invalid_client", "message": "Invalid client credentials."}
                },
            ) from exc

        raw_scopes = client_row["scopes"] or []
        if isinstance(raw_scopes, str):
            import json as _json

            raw_scopes = _json.loads(raw_scopes)
        allowed = set(raw_scopes)
        if scope:
            requested = {s for s in scope.split() if s}
            if not requested.issubset(allowed):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "error": {"code": "invalid_scope", "message": "Scope exceeds client grant."}
                    },
                )
            granted = sorted(requested)
        else:
            granted = sorted(allowed)

        tenant = (
            await session.execute(select(Tenant).where(Tenant.id == client_row["tenant_id"]))
        ).scalar_one_or_none()
        plan = tenant.plan if tenant else "free"

        signing_key = (
            await session.execute(
                select(SigningKey)
                .where(SigningKey.is_active.is_(True))
                .order_by(SigningKey.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if signing_key is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error": {
                        "code": "no_signing_key",
                        "message": "No active signing key configured.",
                    }
                },
            )

    now = datetime.now(UTC)
    ttl = settings.jwt_access_ttl_seconds
    token = jwt.encode(
        {
            "iss": settings.jwt_issuer,
            "aud": settings.jwt_audience,
            "sub": client_row["client_id"],
            "tenant_id": str(client_row["tenant_id"]),
            "role": "integration",
            "plan": plan,
            "scopes": granted,
            "token_type": "client_credentials",
            "jti": str(uuid.uuid4()),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        },
        signing_key.private_key_pem,
        algorithm="RS256",
        headers={"kid": signing_key.kid},
    )
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": ttl,
        "scope": " ".join(granted),
    }


def _paginate_rows(
    rows: list[Any], limit: int, sort_field: str
) -> tuple[list[Any], str | None, bool]:
    has_more = len(rows) > limit
    page = rows[:limit]
    next_cursor = None
    if has_more and page:
        last = page[-1]
        next_cursor = encode_cursor(sort_field, getattr(last, sort_field), last.id)
    return page, next_cursor, has_more


class ProjectService:
    @staticmethod
    async def list_projects(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        status_filter: str | None,
        search: str | None,
        sort: str | None,
        cursor: str | None,
        limit: int,
    ) -> dict[str, Any]:
        sort_field, descending = parse_sort(sort, PROJECT_SORTS, "-created_at")
        cursor_val, cursor_id = decode_cursor(cursor, sort_field) if cursor else (None, None)
        async with tenant_transaction(session, tenant_id):
            rows = await ProjectRepository.list_projects(
                session,
                tenant_id=tenant_id,
                status_filter=status_filter,
                search=search,
                sort_field=sort_field,
                descending=descending,
                cursor_val=cursor_val,
                cursor_id=cursor_id,
                limit=limit,
            )
        page, next_cursor, has_more = _paginate_rows(rows, limit, sort_field)
        return {
            "data": [ProjectOut.model_validate(p).model_dump(mode="json") for p in page],
            "pagination": {"next_cursor": next_cursor, "has_more": has_more},
        }

    @staticmethod
    async def get_project(
        session: AsyncSession, tenant_id: uuid.UUID, project_id: uuid.UUID
    ) -> dict[str, Any]:
        async with tenant_transaction(session, tenant_id):
            proj = await ProjectRepository.get_by_id(session, tenant_id, project_id)
            if proj is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Project not found."}},
                )
            return ProjectOut.model_validate(proj).model_dump(mode="json")

    @staticmethod
    async def create_project(
        session: AsyncSession,
        *,
        principal: AuthPrincipal,
        payload: ProjectCreate,
        idempotency_key: str,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash(payload.model_dump(mode="json"))
        async with tenant_transaction(session, principal.tenant_id):
            reserved, cached_status, cached_body = await reserve_or_replay(
                session,
                tenant_id=principal.tenant_id,
                key=idempotency_key,
                endpoint="POST /api/v1/projects",
                request_hash=req_hash,
            )
            if not reserved:
                return int(cached_status or 200), dict(cached_body or {})

            now = datetime.now(UTC)
            proj = Project(
                id=uuid.uuid4(),
                tenant_id=principal.tenant_id,
                name=payload.name.strip(),
                description=payload.description,
                status=payload.status,
                created_by_id=principal.user_uuid,
                created_at=now,
                updated_at=now,
            )
            session.add(proj)
            await session.flush()
            body = ProjectOut.model_validate(proj).model_dump(mode="json")
            await finalize_idempotency_record(
                session,
                tenant_id=principal.tenant_id,
                key=idempotency_key,
                status_code=201,
                response_body=body,
            )
            return 201, body

    @staticmethod
    async def update_project(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        project_id: uuid.UUID,
        payload: ProjectPatch,
    ) -> dict[str, Any]:
        async with tenant_transaction(session, tenant_id):
            proj = await ProjectRepository.get_by_id(session, tenant_id, project_id)
            if proj is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Project not found."}},
                )
            for field, val in payload.model_dump(exclude_unset=True).items():
                setattr(proj, field, val)
            proj.updated_at = datetime.now(UTC)
            await session.flush()
            return ProjectOut.model_validate(proj).model_dump(mode="json")

    @staticmethod
    async def delete_project(
        session: AsyncSession,
        *,
        principal: AuthPrincipal,
        project_id: uuid.UUID,
    ) -> None:
        async with tenant_transaction(session, principal.tenant_id):
            proj = await ProjectRepository.get_by_id(session, principal.tenant_id, project_id)
            if proj is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Project not found."}},
                )
            await record_audit_log(
                session,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_uuid,
                action="project.deleted",
                resource_type="project",
                resource_id=proj.id,
                metadata={"name": proj.name, "via": "public_api"},
            )
            await session.delete(proj)


class TaskService:
    @staticmethod
    async def list_tasks(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        project_id: uuid.UUID | None,
        status_filter: str | None,
        priority: str | None,
        assignee_id: uuid.UUID | None,
        sort: str | None,
        cursor: str | None,
        limit: int,
    ) -> dict[str, Any]:
        sort_field, descending = parse_sort(sort, TASK_SORTS, "-created_at")
        cursor_val, cursor_id = decode_cursor(cursor, sort_field) if cursor else (None, None)
        async with tenant_transaction(session, tenant_id):
            rows = await TaskRepository.list_tasks(
                session,
                tenant_id=tenant_id,
                project_id=project_id,
                status_filter=status_filter,
                priority=priority,
                assignee_id=assignee_id,
                sort_field=sort_field,
                descending=descending,
                cursor_val=cursor_val,
                cursor_id=cursor_id,
                limit=limit,
            )
        page, next_cursor, has_more = _paginate_rows(rows, limit, sort_field)
        return {
            "data": [TaskOut.model_validate(t).model_dump(mode="json") for t in page],
            "pagination": {"next_cursor": next_cursor, "has_more": has_more},
        }

    @staticmethod
    async def get_task(
        session: AsyncSession, tenant_id: uuid.UUID, task_id: uuid.UUID
    ) -> dict[str, Any]:
        async with tenant_transaction(session, tenant_id):
            task = await TaskRepository.get_by_id(session, tenant_id, task_id)
            if task is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Task not found."}},
                )
            return TaskOut.model_validate(task).model_dump(mode="json")

    @staticmethod
    async def create_task(
        session: AsyncSession,
        *,
        principal: AuthPrincipal,
        payload: TaskCreate,
        idempotency_key: str,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash(payload.model_dump(mode="json"))
        async with tenant_transaction(session, principal.tenant_id):
            reserved, cached_status, cached_body = await reserve_or_replay(
                session,
                tenant_id=principal.tenant_id,
                key=idempotency_key,
                endpoint="POST /api/v1/tasks",
                request_hash=req_hash,
            )
            if not reserved:
                return int(cached_status or 200), dict(cached_body or {})

            proj = await ProjectRepository.get_by_id(
                session, principal.tenant_id, payload.project_id
            )
            if proj is None:
                raise HTTPException(
                    status_code=404,
                    detail={
                        "error": {"code": "not_found", "message": "Project not found in workspace."}
                    },
                )
            now = datetime.now(UTC)
            task = Task(
                id=uuid.uuid4(),
                tenant_id=principal.tenant_id,
                project_id=payload.project_id,
                title=payload.title.strip(),
                description=payload.description,
                assignee_id=payload.assignee_id,
                created_by_id=principal.user_uuid,
                status=payload.status,
                priority=payload.priority,
                due_date=payload.due_date,
                created_at=now,
                updated_at=now,
            )
            session.add(task)
            await session.flush()
            body = TaskOut.model_validate(task).model_dump(mode="json")
            await finalize_idempotency_record(
                session,
                tenant_id=principal.tenant_id,
                key=idempotency_key,
                status_code=201,
                response_body=body,
            )
            return 201, body

    @staticmethod
    async def update_task(
        session: AsyncSession,
        *,
        principal: AuthPrincipal,
        task_id: uuid.UUID,
        payload: TaskPatch,
    ) -> dict[str, Any]:
        async with tenant_transaction(session, principal.tenant_id):
            task = await TaskRepository.get_by_id(session, principal.tenant_id, task_id)
            if task is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Task not found."}},
                )
            if (
                principal.role == "member"
                and principal.user_uuid is not None
                and task.assignee_id != principal.user_uuid
                and task.created_by_id != principal.user_uuid
            ):
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error": {
                            "code": "forbidden",
                            "message": "Members can only update own/assigned tasks.",
                        }
                    },
                )
            for field, val in payload.model_dump(exclude_unset=True).items():
                setattr(task, field, val)
            task.updated_at = datetime.now(UTC)
            await session.flush()
            return TaskOut.model_validate(task).model_dump(mode="json")

    @staticmethod
    async def delete_task(
        session: AsyncSession, *, principal: AuthPrincipal, task_id: uuid.UUID
    ) -> None:
        async with tenant_transaction(session, principal.tenant_id):
            task = await TaskRepository.get_by_id(session, principal.tenant_id, task_id)
            if task is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Task not found."}},
                )
            await record_audit_log(
                session,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_uuid,
                action="task.deleted",
                resource_type="task",
                resource_id=task.id,
                metadata={"title": task.title, "via": "public_api"},
            )
            await session.delete(task)


class CommentService:
    @staticmethod
    async def list_comments(
        session: AsyncSession,
        *,
        tenant_id: uuid.UUID,
        task_id: uuid.UUID | None,
        sort: str | None,
        cursor: str | None,
        limit: int,
    ) -> dict[str, Any]:
        sort_field, descending = parse_sort(sort, COMMENT_SORTS, "created_at")
        cursor_val, cursor_id = decode_cursor(cursor, sort_field) if cursor else (None, None)
        async with tenant_transaction(session, tenant_id):
            rows = await CommentRepository.list_comments(
                session,
                tenant_id=tenant_id,
                task_id=task_id,
                sort_field=sort_field,
                descending=descending,
                cursor_val=cursor_val,
                cursor_id=cursor_id,
                limit=limit,
            )
        page, next_cursor, has_more = _paginate_rows(rows, limit, sort_field)
        return {
            "data": [CommentOut.model_validate(c).model_dump(mode="json") for c in page],
            "pagination": {"next_cursor": next_cursor, "has_more": has_more},
        }

    @staticmethod
    async def get_comment(
        session: AsyncSession, tenant_id: uuid.UUID, comment_id: uuid.UUID
    ) -> dict[str, Any]:
        async with tenant_transaction(session, tenant_id):
            comment = await CommentRepository.get_by_id(session, tenant_id, comment_id)
            if comment is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Comment not found."}},
                )
            return CommentOut.model_validate(comment).model_dump(mode="json")

    @staticmethod
    async def create_comment(
        session: AsyncSession,
        *,
        principal: AuthPrincipal,
        payload: CommentCreate,
        idempotency_key: str,
    ) -> tuple[int, dict[str, Any]]:
        req_hash = compute_request_hash(payload.model_dump(mode="json"))
        async with tenant_transaction(session, principal.tenant_id):
            reserved, cached_status, cached_body = await reserve_or_replay(
                session,
                tenant_id=principal.tenant_id,
                key=idempotency_key,
                endpoint="POST /api/v1/comments",
                request_hash=req_hash,
            )
            if not reserved:
                return int(cached_status or 200), dict(cached_body or {})

            task = await TaskRepository.get_by_id(session, principal.tenant_id, payload.task_id)
            if task is None:
                raise HTTPException(
                    status_code=404,
                    detail={
                        "error": {"code": "not_found", "message": "Task not found in workspace."}
                    },
                )
            now = datetime.now(UTC)
            comment = Comment(
                id=uuid.uuid4(),
                tenant_id=principal.tenant_id,
                task_id=payload.task_id,
                author_id=principal.user_uuid,
                content=payload.content.strip(),
                created_at=now,
                updated_at=now,
            )
            session.add(comment)
            await session.flush()
            body = CommentOut.model_validate(comment).model_dump(mode="json")
            await finalize_idempotency_record(
                session,
                tenant_id=principal.tenant_id,
                key=idempotency_key,
                status_code=201,
                response_body=body,
            )
            return 201, body

    @staticmethod
    async def update_comment(
        session: AsyncSession,
        *,
        principal: AuthPrincipal,
        comment_id: uuid.UUID,
        payload: CommentPatch,
    ) -> dict[str, Any]:
        async with tenant_transaction(session, principal.tenant_id):
            comment = await CommentRepository.get_by_id(session, principal.tenant_id, comment_id)
            if comment is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Comment not found."}},
                )
            if (
                principal.role == "member"
                and principal.user_uuid is not None
                and comment.author_id != principal.user_uuid
            ):
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error": {
                            "code": "forbidden",
                            "message": "Members can only edit their own comments.",
                        }
                    },
                )
            comment.content = payload.content.strip()
            comment.updated_at = datetime.now(UTC)
            await session.flush()
            return CommentOut.model_validate(comment).model_dump(mode="json")

    @staticmethod
    async def delete_comment(
        session: AsyncSession, *, principal: AuthPrincipal, comment_id: uuid.UUID
    ) -> None:
        async with tenant_transaction(session, principal.tenant_id):
            comment = await CommentRepository.get_by_id(session, principal.tenant_id, comment_id)
            if comment is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "not_found", "message": "Comment not found."}},
                )
            if (
                principal.role == "member"
                and principal.user_uuid is not None
                and comment.author_id != principal.user_uuid
            ):
                raise HTTPException(
                    status_code=403,
                    detail={
                        "error": {
                            "code": "forbidden",
                            "message": "Members can only delete their own comments.",
                        }
                    },
                )
            await record_audit_log(
                session,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_uuid,
                action="comment.deleted",
                resource_type="comment",
                resource_id=comment.id,
                metadata={"via": "public_api"},
            )
            await session.delete(comment)
