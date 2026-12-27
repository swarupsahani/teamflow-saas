from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from public_api.database import get_db_session
from public_api.idempotency import require_idempotency_key
from public_api.rate_limit import enforce_tenant_rate_limit
from public_api.schemas.v1 import CommentCreate, CommentListOut, CommentOut, CommentPatch
from public_api.security import AuthPrincipal, require_scope
from public_api.services.domain import CommentService

router = APIRouter(prefix="/comments", tags=["Comments"])


@router.get("", response_model=CommentListOut)
async def list_comments(
    task_id: uuid.UUID | None = Query(default=None),
    sort: str | None = Query(default="created_at"),
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    principal: AuthPrincipal = Depends(require_scope("comments:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await CommentService.list_comments(
        session,
        tenant_id=principal.tenant_id,
        task_id=task_id,
        sort=sort,
        cursor=cursor,
        limit=limit,
    )


@router.post("", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
async def create_comment(
    payload: CommentCreate,
    idempotency_key: str = Depends(require_idempotency_key),
    principal: AuthPrincipal = Depends(require_scope("comments:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    code, body = await CommentService.create_comment(
        session,
        principal=principal,
        payload=payload,
        idempotency_key=idempotency_key,
    )
    return JSONResponse(status_code=code, content=body)


@router.get("/{comment_id}", response_model=CommentOut)
async def get_comment(
    comment_id: uuid.UUID,
    principal: AuthPrincipal = Depends(require_scope("comments:read")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await CommentService.get_comment(session, principal.tenant_id, comment_id)


@router.patch("/{comment_id}", response_model=CommentOut)
async def update_comment(
    comment_id: uuid.UUID,
    payload: CommentPatch,
    principal: AuthPrincipal = Depends(require_scope("comments:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    return await CommentService.update_comment(
        session,
        principal=principal,
        comment_id=comment_id,
        payload=payload,
    )


@router.delete("/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comment(
    comment_id: uuid.UUID,
    principal: AuthPrincipal = Depends(require_scope("comments:write")),
    session: AsyncSession = Depends(get_db_session),
):
    await enforce_tenant_rate_limit(principal.tenant_id, principal.plan)
    await CommentService.delete_comment(session, principal=principal, comment_id=comment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
