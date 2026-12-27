from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.database import get_db_session
from public_api.idempotency import require_idempotency_key
from public_api.rate_limit import enforce_tenant_rate_limit
from public_api.schemas.v1 import TaskCreate, TaskListOut, TaskOut, TaskPatch
from public_api.security import AuthPrincipal, require_scope
from public_api.services.domain import TaskService

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.get("", response_model=TaskListOut)
async def list_tasks(
    project_id: uuid.UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    assignee_id: uuid.UUID | None = Query(default=None),
    sort: str | None = Query(default="-created_at"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: AuthPrincipal = Depends(require_scope("tasks:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await TaskService.list_tasks(
        session,
        tenant_id=principal.tenant_id,
        project_id=project_id,
        status_filter=status_filter,
        priority=priority,
        assignee_id=assignee_id,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )


@router.post("", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    idempotency_key: str = Depends(require_idempotency_key),
    principal: AuthPrincipal = Depends(require_scope("tasks:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    code, body = await TaskService.create_task(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=body)


@router.get("/{task_id}", response_model=TaskOut)
async def get_task(
    task_id: uuid.UUID,
    principal: AuthPrincipal = Depends(require_scope("tasks:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await TaskService.get_task(session, principal.tenant_id, task_id)


@router.patch("/{task_id}", response_model=TaskOut)
async def update_task(
    task_id: uuid.UUID,
    payload: TaskPatch,
    principal: AuthPrincipal = Depends(require_scope("tasks:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await TaskService.update_task(
        session,
        principal=principal,
        task_id=task_id,
        payload=payload,
    )


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: uuid.UUID,
    principal: AuthPrincipal = Depends(require_scope("tasks:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    await TaskService.delete_task(session, principal=principal, task_id=task_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
