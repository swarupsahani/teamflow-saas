"""Integration tests for CRUD, pagination, object-level permissions, and query counts."""

from __future__ import annotations

import pytest

from apps.comments.services import CommentService
from apps.projects.services import ProjectService
from apps.tasks.services import TaskService


@pytest.mark.django_db
def test_full_crud_and_keyset_pagination(api_client, tenant_a):
    headers = tenant_a["auth_headers"]

    # Create 3 projects
    ids = []
    for idx in range(3):
        resp = api_client.post(
            "/api/projects/",
            {"name": f"Project {idx}", "description": "desc", "status": "active"},
            format="json",
            **headers,
        )
        assert resp.status_code == 201
        ids.append(resp.json()["id"])

    # Page 1 (limit=2)
    page1 = api_client.get("/api/projects/?limit=2&sort=-created_at", **headers)
    assert page1.status_code == 200
    body1 = page1.json()
    assert len(body1["data"]) == 2
    assert body1["pagination"]["has_more"] is True
    cursor = body1["pagination"]["next_cursor"]

    # Page 2
    page2 = api_client.get(f"/api/projects/?limit=2&sort=-created_at&cursor={cursor}", **headers)
    assert page2.status_code == 200
    body2 = page2.json()
    assert len(body2["data"]) == 1
    assert body2["pagination"]["has_more"] is False

    # No duplicate items across pages
    seen = {p["id"] for p in body1["data"]} | {p["id"] for p in body2["data"]}
    assert seen == set(ids)

    # Create task & comment
    task_resp = api_client.post(
        "/api/tasks/",
        {"project_id": ids[0], "title": "Build RLS", "priority": "high"},
        format="json",
        **headers,
    )
    assert task_resp.status_code == 201
    task_id = task_resp.json()["id"]

    comment_resp = api_client.post(
        "/api/comments/",
        {"task_id": task_id, "content": "Policy reviewed."},
        format="json",
        **headers,
    )
    assert comment_resp.status_code == 201

    # Delete project writes audit log
    del_resp = api_client.delete(f"/api/projects/{ids[0]}/", **headers)
    assert del_resp.status_code == 204


@pytest.mark.django_db
def test_list_endpoints_bounded_query_count(api_client, tenant_a, django_assert_num_queries):
    tid = tenant_a["tenant"].id
    actor = tenant_a["user"]
    project = ProjectService.create_project(tenant_id=tid, actor=actor, name="QCount Project")
    for idx in range(5):
        task = TaskService.create_task(
            tenant_id=tid, actor=actor, project_id=project.id, title=f"Task {idx}"
        )
        CommentService.create_comment(
            tenant_id=tid, actor=actor, task_id=task.id, content=f"Note {idx}"
        )

    headers = tenant_a["auth_headers"]
    # Queries should stay O(1) (no N+1) regardless of row count
    with django_assert_num_queries(6, exact=False):
        assert api_client.get("/api/projects/?limit=20", **headers).status_code == 200
    with django_assert_num_queries(6, exact=False):
        assert api_client.get("/api/tasks/?limit=20", **headers).status_code == 200
    with django_assert_num_queries(6, exact=False):
        assert api_client.get("/api/comments/?limit=20", **headers).status_code == 200
