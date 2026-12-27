"""FastAPI v1 app & SSRF DNS + key rotation coverage tests."""

from __future__ import annotations

import socket
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from django.core.management import call_command
from fastapi.testclient import TestClient

from apps.webhooks.ssrf import UnsafeWebhookURLError, validate_webhook_url
from public_api.database import get_db_session
from public_api.main import app
from public_api.security import AuthPrincipal, get_current_principal


def test_fastapi_health_live_and_openapi():
    client = TestClient(app)
    resp = client.get("/health/live")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    spec = client.get("/api/v1/openapi.json")
    assert spec.status_code == 200
    assert "/api/v1/projects" in spec.json()["paths"]
    assert "/api/v1/tasks" in spec.json()["paths"]
    assert "/api/v1/comments" in spec.json()["paths"]
    assert "/api/v1/oauth/token" in spec.json()["paths"]


def test_fastapi_oauth_rejects_bad_grant_type():
    client = TestClient(app)
    resp = client.post(
        "/api/v1/oauth/token",
        data={"grant_type": "password", "client_id": "x", "client_secret": "y"},
    )
    assert resp.status_code == 400


def test_fastapi_v1_routers_with_dependency_overrides():
    tid = uuid.uuid4()
    pid = uuid.uuid4()
    task_id = uuid.uuid4()
    cid = uuid.uuid4()
    now = datetime.now(UTC)

    principal = AuthPrincipal(
        subject=str(uuid.uuid4()),
        tenant_id=tid,
        role="owner",
        scopes=frozenset(
            {
                "projects:read",
                "projects:write",
                "tasks:read",
                "tasks:write",
                "comments:read",
                "comments:write",
            }
        ),
        token_type="user",
        plan="pro",
    )

    async def _fake_principal():
        return principal

    async def _fake_session():
        yield AsyncMock()

    app.dependency_overrides[get_current_principal] = _fake_principal
    app.dependency_overrides[get_db_session] = _fake_session
    client = TestClient(app)

    proj_data = {
        "id": str(pid),
        "name": "Alpha",
        "description": "",
        "status": "active",
        "created_by_id": None,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    task_data = {
        "id": str(task_id),
        "project_id": str(pid),
        "title": "Task 1",
        "description": "",
        "assignee_id": None,
        "created_by_id": None,
        "status": "open",
        "priority": "medium",
        "due_date": None,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    comment_data = {
        "id": str(cid),
        "task_id": str(task_id),
        "author_id": None,
        "content": "Hi",
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    list_meta = {"next_cursor": None, "has_more": False}

    try:
        with (
            patch("public_api.routers.v1.projects.enforce_tenant_rate_limit", new=AsyncMock()),
            patch("public_api.routers.v1.tasks.enforce_tenant_rate_limit", new=AsyncMock()),
            patch("public_api.routers.v1.comments.enforce_tenant_rate_limit", new=AsyncMock()),
            patch(
                "public_api.routers.v1.projects.ProjectService.list_projects",
                new=AsyncMock(return_value={"data": [proj_data], "pagination": list_meta}),
            ),
            patch(
                "public_api.routers.v1.projects.ProjectService.create_project",
                new=AsyncMock(return_value=(201, proj_data)),
            ),
            patch(
                "public_api.routers.v1.projects.ProjectService.get_project",
                new=AsyncMock(return_value=proj_data),
            ),
            patch(
                "public_api.routers.v1.projects.ProjectService.update_project",
                new=AsyncMock(return_value=proj_data),
            ),
            patch(
                "public_api.routers.v1.projects.ProjectService.delete_project",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "public_api.routers.v1.tasks.TaskService.list_tasks",
                new=AsyncMock(return_value={"data": [task_data], "pagination": list_meta}),
            ),
            patch(
                "public_api.routers.v1.tasks.TaskService.create_task",
                new=AsyncMock(return_value=(201, task_data)),
            ),
            patch(
                "public_api.routers.v1.tasks.TaskService.get_task",
                new=AsyncMock(return_value=task_data),
            ),
            patch(
                "public_api.routers.v1.tasks.TaskService.update_task",
                new=AsyncMock(return_value=task_data),
            ),
            patch(
                "public_api.routers.v1.tasks.TaskService.delete_task",
                new=AsyncMock(return_value=None),
            ),
            patch(
                "public_api.routers.v1.comments.CommentService.list_comments",
                new=AsyncMock(return_value={"data": [comment_data], "pagination": list_meta}),
            ),
            patch(
                "public_api.routers.v1.comments.CommentService.create_comment",
                new=AsyncMock(return_value=(201, comment_data)),
            ),
            patch(
                "public_api.routers.v1.comments.CommentService.get_comment",
                new=AsyncMock(return_value=comment_data),
            ),
            patch(
                "public_api.routers.v1.comments.CommentService.update_comment",
                new=AsyncMock(return_value=comment_data),
            ),
            patch(
                "public_api.routers.v1.comments.CommentService.delete_comment",
                new=AsyncMock(return_value=None),
            ),
        ):
            assert client.get("/api/v1/projects").status_code == 200
            assert (
                client.post(
                    "/api/v1/projects",
                    json={"name": "Alpha"},
                    headers={"Idempotency-Key": "k1"},
                ).status_code
                == 201
            )
            assert client.get(f"/api/v1/projects/{pid}").status_code == 200
            assert client.patch(f"/api/v1/projects/{pid}", json={"name": "B"}).status_code == 200
            assert client.delete(f"/api/v1/projects/{pid}").status_code == 204

            assert client.get("/api/v1/tasks").status_code == 200
            assert (
                client.post(
                    "/api/v1/tasks",
                    json={"project_id": str(pid), "title": "Task 1"},
                    headers={"Idempotency-Key": "k2"},
                ).status_code
                == 201
            )
            assert client.get(f"/api/v1/tasks/{task_id}").status_code == 200
            assert client.patch(f"/api/v1/tasks/{task_id}", json={"title": "T2"}).status_code == 200
            assert client.delete(f"/api/v1/tasks/{task_id}").status_code == 204

            assert client.get("/api/v1/comments").status_code == 200
            assert (
                client.post(
                    "/api/v1/comments",
                    json={"task_id": str(task_id), "content": "Hi"},
                    headers={"Idempotency-Key": "k3"},
                ).status_code
                == 201
            )
            assert client.get(f"/api/v1/comments/{cid}").status_code == 200
            assert (
                client.patch(f"/api/v1/comments/{cid}", json={"content": "Bye"}).status_code == 200
            )
            assert client.delete(f"/api/v1/comments/{cid}").status_code == 204
    finally:
        app.dependency_overrides.clear()


def test_ssrf_dns_resolution_checks():
    public_entry = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    private_entry = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.99", 443))]

    with patch("apps.webhooks.ssrf.socket.getaddrinfo", return_value=public_entry):
        assert validate_webhook_url("https://hooks.example.com/ok") == ["93.184.216.34"]

    with (
        patch("apps.webhooks.ssrf.socket.getaddrinfo", return_value=private_entry),
        pytest.raises(UnsafeWebhookURLError),
    ):
        validate_webhook_url("https://evil.example.com/rebind")

    with (
        patch("apps.webhooks.ssrf.socket.getaddrinfo", side_effect=socket.gaierror("nxdomain")),
        pytest.raises(UnsafeWebhookURLError),
    ):
        validate_webhook_url("https://nonexistent.invalid/hook")

    assert validate_webhook_url("https://93.184.216.34/hook") == ["93.184.216.34"]


@pytest.mark.django_db
def test_rotate_signing_key_management_command():
    out = MagicMock()
    call_command("rotate_signing_key", stdout=out)
    assert out.write.called
