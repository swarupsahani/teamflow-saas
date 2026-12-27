from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.database import get_db_session
from public_api.idempotency import require_idempotency_key
from public_api.rate_limit import enforce_tenant_rate_limit
from public_api.schemas.v1 import ProjectCreate, ProjectListOut, ProjectOut, ProjectPatch
from public_api.security import AuthPrincipal, require_scope
from public_api.services.domain import ProjectService

router = APIRouter(prefix="/projects", tags=["Projects"])


@router.get("", response_model=ProjectListOut)
async def list_projects(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    sort: str | None = Query(default="-created_at"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: AuthPrincipal = Depends(require_scope("projects:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await ProjectService.list_projects(
        session,
        tenant_id=principal.tenant_id,
        status_filter=status_filter,
        search=search,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    idempotency_key: str = Depends(require_idempotency_key),
    principal: AuthPrincipal = Depends(require_scope("projects:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    code, body = await ProjectService.create_project(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=body)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(
    project_id: uuid.UUID,
    principal: AuthPrincipal = Depends(require_scope("projects:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await ProjectService.get_project(session, principal.tenant_id, project_id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def update_project(
    project_id: uuid.UUID,
    payload: ProjectPatch,
    principal: AuthPrincipal = Depends(require_scope("projects:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await ProjectService.update_project(
        session,
        tenant_id=principal.tenant_id,
        project_id=project_id,
        payload=payload,
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: uuid.UUID,
    principal: AuthPrincipal = Depends(require_scope("projects:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    await ProjectService.delete_project(session, principal=principal, project_id=project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
