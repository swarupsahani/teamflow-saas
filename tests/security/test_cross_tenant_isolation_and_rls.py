"""Cross-tenant isolation tests (API layer + raw PostgreSQL RLS as restricted app role)."""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest

from apps.comments.services import CommentService
from apps.projects.services import ProjectService
from apps.tasks.services import TaskService


@pytest.mark.django_db
def test_api_cross_tenant_isolation_all_resources(api_client, tenant_a, tenant_b):
    project = ProjectService.create_project(
        tenant_id=tenant_a["tenant"].id, actor=tenant_a["user"], name="Tenant A Secret"
    )
    task = TaskService.create_task(
        tenant_id=tenant_a["tenant"].id,
        actor=tenant_a["user"],
        project_id=project.id,
        title="Secret Task",
    )
    comment = CommentService.create_comment(
        tenant_id=tenant_a["tenant"].id,
        actor=tenant_a["user"],
        task_id=task.id,
        content="Confidential note",
    )

    headers_b = tenant_b["auth_headers"]

    # Tenant B cannot list Tenant A resources
    assert api_client.get("/api/projects/", **headers_b).json()["data"] == []
    assert api_client.get("/api/tasks/", **headers_b).json()["data"] == []
    assert api_client.get("/api/comments/", **headers_b).json()["data"] == []

    # Tenant B cannot read/update/delete Tenant A resources by ID
    assert api_client.get(f"/api/projects/{project.id}/", **headers_b).status_code == 404
    assert api_client.patch(f"/api/projects/{project.id}/", {"name": "Hacked"}, format="json", **headers_b).status_code == 404
    assert api_client.delete(f"/api/projects/{project.id}/", **headers_b).status_code == 404
    assert api_client.get(f"/api/tasks/{task.id}/", **headers_b).status_code == 404
    assert api_client.get(f"/api/comments/{comment.id}/", **headers_b).status_code == 404


@pytest.mark.django_db
def test_raw_sql_rls_blocks_cross_tenant_access_with_app_role(tenant_a, tenant_b):
    """Connect directly as restricted `teamflow_app` role and verify PostgreSQL RLS."""
    app_db_url = os.getenv("APP_TEST_DATABASE_URL")
    if not app_db_url:
        pytest.skip("Set APP_TEST_DATABASE_URL to execute live PostgreSQL RLS enforcement test.")

    project_a = ProjectService.create_project(
        tenant_id=tenant_a["tenant"].id, actor=tenant_a["user"], name="RLS Protected Project"
    )

    with psycopg.connect(app_db_url) as conn:
        with conn.cursor() as cur:
            # 1. Confirm role cannot bypass RLS
            cur.execute("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            is_super, bypass_rls = cur.fetchone()
            assert is_super is False
            assert bypass_rls is False

            # 2. Without app.tenant_id set -> 0 rows visible
            cur.execute("SELECT id FROM projects WHERE id = %s", [str(project_a.id)])
            assert cur.fetchall() == []

            # 3. With Tenant B context -> 0 rows from Tenant A visible
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", [str(tenant_b["tenant"].id)])
            cur.execute("SELECT id FROM projects WHERE id = %s", [str(project_a.id)])
            assert cur.fetchall() == []

            # 4. Attempting to INSERT a row for Tenant A under Tenant B context must fail WITH CHECK
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                cur.execute(
                    """
                    INSERT INTO projects (id, tenant_id, name, description, status, created_at, updated_at)
                    VALUES (%s, %s, 'Spoofed', '', 'active', now(), now())
                    """,
                    [str(uuid.uuid4()), str(tenant_a["tenant"].id)],
                )
            conn.rollback()

            # 5. With Tenant A context -> row IS visible
            cur.execute("SELECT set_config('app.tenant_id', %s, true)", [str(tenant_a["tenant"].id)])
            cur.execute("SELECT id FROM projects WHERE id = %s", [str(project_a.id)])
            rows = cur.fetchall()
            assert len(rows) == 1
            assert str(rows[0][0]) == str(project_a.id)
