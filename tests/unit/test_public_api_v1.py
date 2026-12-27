"""Unit tests for FastAPI Public API v1 modules (pagination, schemas, security, routers)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from public_api.pagination import decode_cursor, encode_cursor, parse_sort
from public_api.schemas.v1 import (
    CommentCreate,
    CommentOut,
    ProjectCreate,
    ProjectOut,
    TaskCreate,
    TaskOut,
)
from public_api.security import AuthPrincipal, JWKSCache, get_current_principal, require_scope
from public_api.services.domain import _paginate_rows


def test_fastapi_cursor_and_sort():
    now = datetime.now(UTC)
    item_id = uuid.uuid4()
    cursor = encode_cursor("created_at", now, item_id)
    val, decoded_id = decode_cursor(cursor, "created_at")
    assert decoded_id == str(item_id)
    assert val.startswith(str(now.year))

    field, desc = parse_sort("-created_at", {"created_at", "name"})
    assert field == "created_at" and desc is True

    with pytest.raises(HTTPException):
        parse_sort("invalid_col", {"created_at"})
    with pytest.raises(HTTPException):
        decode_cursor("badcursor", "created_at")
    with pytest.raises(HTTPException):
        decode_cursor(cursor[:-2] + "xx", "created_at")
    with pytest.raises(HTTPException):
        decode_cursor(cursor, "name")


def test_fastapi_schemas_forbid_extra_fields():
    proj = ProjectCreate(name="Demo", description="desc", status="active")
    assert proj.name == "Demo"
    with pytest.raises(Exception):
        ProjectCreate(name="Bad", tenant_id="spoofed")

    task = TaskCreate(project_id=uuid.uuid4(), title="T1")
    assert task.status == "open"
    comment = CommentCreate(task_id=uuid.uuid4(), content="Hi")
    assert comment.content == "Hi"

    now = datetime.now(UTC)
    assert (
        ProjectOut(
            id=uuid.uuid4(),
            name="P",
            description="",
            status="active",
            created_by_id=None,
            created_at=now,
            updated_at=now,
        ).status
        == "active"
    )
    assert (
        TaskOut(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            title="T",
            description="",
            assignee_id=None,
            created_by_id=None,
            status="open",
            priority="medium",
            due_date=None,
            created_at=now,
            updated_at=now,
        ).priority
        == "medium"
    )
    assert (
        CommentOut(
            id=uuid.uuid4(),
            task_id=uuid.uuid4(),
            author_id=None,
            content="C",
            created_at=now,
            updated_at=now,
        ).content
        == "C"
    )


def test_paginate_rows_helper():
    now = datetime.now(UTC)
    objs = [
        MagicMock(id=uuid.uuid4(), created_at=now),
        MagicMock(id=uuid.uuid4(), created_at=now),
        MagicMock(id=uuid.uuid4(), created_at=now),
    ]
    page, next_cursor, has_more = _paginate_rows(objs, limit=2, sort_field="created_at")
    assert len(page) == 2
    assert has_more is True
    assert next_cursor is not None


@pytest.mark.asyncio
async def test_fastapi_security_principal_and_scopes():
    tid = uuid.uuid4()
    uid = uuid.uuid4()
    principal = AuthPrincipal(
        subject=str(uid),
        tenant_id=tid,
        role="admin",
        scopes=frozenset({"projects:read"}),
        token_type="user",
        plan="pro",
    )
    assert principal.is_user is True
    assert principal.user_uuid == uid

    ok_checker = require_scope("projects:read")
    assert await ok_checker(principal) == principal

    bad_checker = require_scope("projects:write")
    with pytest.raises(HTTPException) as exc:
        await bad_checker(principal)
    assert exc.value.status_code == 403

    fake_req = MagicMock()
    with pytest.raises(HTTPException) as exc_unauth:
        await get_current_principal(fake_req, None)
    assert exc_unauth.value.status_code == 401

    creds = MagicMock(scheme="Bearer", credentials="fake.jwt.token")
    claims = {
        "sub": str(uid),
        "tenant_id": str(tid),
        "role": "owner",
        "scopes": ["projects:read"],
        "token_type": "user",
        "plan": "pro",
    }
    with patch("public_api.security.decode_and_verify_jwt", new=AsyncMock(return_value=claims)):
        resolved = await get_current_principal(fake_req, creds)
    assert resolved.tenant_id == tid


@pytest.mark.asyncio
async def test_jwks_cache_refreshes_on_unknown_kid():
    cache = JWKSCache()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"keys": [{"kid": "k1", "kty": "RSA"}]}
    mock_resp.raise_for_status.return_value = None
    mock_client = AsyncMock()
    mock_client.get.return_value = mock_resp
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    with patch("public_api.security.httpx.AsyncClient", return_value=mock_client):
        jwk = await cache.get_jwk("k1")
    assert jwk == {"kid": "k1", "kty": "RSA"}
