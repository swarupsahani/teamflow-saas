"""Integration tests covering Django auth, invitations, RBAC, dashboard cache, tasks, comments, and webhooks."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.utils import timezone

from apps.comments.services import CommentService
from apps.identity.services import AuthService
from apps.notifications.models import Notification
from apps.projects.services import ProjectService
from apps.tasks.services import TaskService
from apps.tenancy.cache import TenantDashboardCacheService
from apps.tenancy.exceptions import DomainError, ForbiddenError
from apps.tenancy.models import Invitation, RoleName
from apps.tenancy.services import TenancyService
from apps.tenancy.tasks import (
    cleanup_expired_invitations,
    send_invitation_email,
    send_welcome_email,
)
from apps.webhooks.models import DeliveryStatus, WebhookDelivery, WebhookEndpoint
from apps.webhooks.services import sign_webhook_payload
from apps.webhooks.tasks import deliver_webhook


@pytest.mark.django_db
def test_auth_login_refresh_logout_and_jwks_views(api_client, tenant_a):
    # Login success
    login_resp = api_client.post(
        "/api/auth/login/",
        {"email": tenant_a["user"].email, "password": "StrongPassword123!"},
        format="json",
    )
    assert login_resp.status_code == 200
    refresh_token = login_resp.json()["tokens"]["refresh_token"]

    # Login wrong password -> 403
    bad_resp = api_client.post(
        "/api/auth/login/",
        {"email": tenant_a["user"].email, "password": "WrongPassword!"},
        format="json",
    )
    assert bad_resp.status_code == 403

    # JWKS
    jwks_resp = api_client.get("/api/auth/jwks/")
    assert jwks_resp.status_code == 200
    assert len(jwks_resp.json()["keys"]) >= 1

    # Refresh
    ref_resp = api_client.post(
        "/api/auth/refresh/", {"refresh_token": refresh_token}, format="json"
    )
    assert ref_resp.status_code == 200
    new_refresh = ref_resp.json()["tokens"]["refresh_token"]

    # Logout
    out_resp = api_client.post("/api/auth/logout/", {"refresh_token": new_refresh}, format="json")
    assert out_resp.status_code == 200

    # OAuth clients view
    oauth_resp = api_client.post(
        "/api/integrations/clients/",
        {"name": "Bot", "scopes": ["projects:read", "tasks:read"]},
        format="json",
        **tenant_a["auth_headers"],
    )
    assert oauth_resp.status_code == 201
    assert "client_secret" in oauth_resp.json()
    assert (
        api_client.get("/api/integrations/clients/", **tenant_a["auth_headers"]).status_code == 200
    )


@pytest.mark.django_db
def test_signup_invitations_members_roles_and_dashboard_views(api_client):
    signup_resp = api_client.post(
        "/api/auth/signup/",
        {
            "company_name": "Flow Corp",
            "slug": "flow-corp",
            "email": "boss@flow.example",
            "full_name": "Boss",
            "password": "StrongPassword123!",
            "plan": "pro",
        },
        format="json",
    )
    assert signup_resp.status_code == 201
    owner_headers = {"HTTP_AUTHORIZATION": f"Bearer {signup_resp.json()['tokens']['access_token']}"}
    tenant_id = signup_resp.json()["tenant"]["id"]

    assert api_client.get("/api/tenants/current/", **owner_headers).status_code == 200

    # Invite member via service to capture raw token
    actor = AuthService.decode_access_token(signup_resp.json()["tokens"]["access_token"])["sub"]
    from apps.identity.models import User

    owner = User.objects.get(id=actor)
    inv, raw_token = TenancyService.invite_member(
        tenant_id=tenant_id,
        actor=owner,
        email="member@flow.example",
        role_name=RoleName.MEMBER,
    )
    assert inv.email == "member@flow.example"

    # Also exercise invitation API endpoint
    inv_resp = api_client.post(
        "/api/invitations/",
        {"email": "reader@flow.example", "role": "read-only"},
        format="json",
        **owner_headers,
    )
    assert inv_resp.status_code == 201

    # Cannot invite owner
    with pytest.raises(DomainError):
        TenancyService.invite_member(
            tenant_id=tenant_id,
            actor=owner,
            email="dup-owner@flow.example",
            role_name=RoleName.OWNER,
        )

    # Accept invitation
    accept_resp = api_client.post(
        "/api/invitations/accept/",
        {"token": raw_token, "full_name": "Member One", "password": "StrongPassword123!"},
        format="json",
    )
    assert accept_resp.status_code == 200
    member_id = accept_resp.json()["user"]["id"]
    member_headers = {
        "HTTP_AUTHORIZATION": f"Bearer {accept_resp.json()['tokens']['access_token']}"
    }

    # List members & promote role
    members_resp = api_client.get("/api/members/", **owner_headers)
    assert members_resp.status_code == 200
    member_membership_id = next(
        m["id"] for m in members_resp.json()["data"] if m["user_id"] == member_id
    )
    patch_resp = api_client.patch(
        f"/api/members/{member_membership_id}/role/",
        {"role": "admin"},
        format="json",
        **owner_headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["role"] == "admin"

    # Dashboard stats (MISS then HIT via Redis cache)
    d1 = api_client.get("/api/dashboard/stats/", **owner_headers)
    d2 = api_client.get("/api/dashboard/stats/", **owner_headers)
    assert d1.status_code == 200 and d2.status_code == 200
    TenantDashboardCacheService.invalidate(tenant_id)

    # Audit logs
    audit_resp = api_client.get("/api/audit-logs/", **owner_headers)
    assert audit_resp.status_code == 200

    # Notifications
    notif = Notification.objects.create(
        tenant_id=tenant_id,
        user_id=member_id,
        event="task.assigned",
        message="You were assigned a task",
    )
    assert api_client.get("/api/notifications/", **member_headers).status_code == 200
    assert (
        api_client.post(f"/api/notifications/{notif.id}/read/", **member_headers).status_code == 200
    )


@pytest.mark.django_db
def test_object_level_permissions_and_project_task_comment_updates(api_client, tenant_a):
    tid = tenant_a["tenant"].id
    owner = tenant_a["user"]
    headers = tenant_a["auth_headers"]

    proj = ProjectService.create_project(tenant_id=tid, actor=owner, name="Alpha")
    updated = ProjectService.update_project(
        tenant_id=tid, project_id=proj.id, actor=owner, updates={"status": "completed"}
    )
    assert updated.status == "completed"

    # Member A creates & updates own task/comment; Member B cannot edit them
    _inv_a, tok_a = TenancyService.invite_member(
        tenant_id=tid, actor=owner, email="m1@a.example", role_name=RoleName.MEMBER
    )
    _inv_b, tok_b = TenancyService.invite_member(
        tenant_id=tid, actor=owner, email="m2@a.example", role_name=RoleName.MEMBER
    )
    _, user_a, _ = TenancyService.accept_invitation(
        raw_token=tok_a, full_name="M1", password="StrongPassword123!"
    )
    _, user_b, _ = TenancyService.accept_invitation(
        raw_token=tok_b, full_name="M2", password="StrongPassword123!"
    )

    task = TaskService.create_task(
        tenant_id=tid, actor=user_a, project_id=proj.id, title="T1", assignee_id=user_a.id
    )
    TaskService.update_task(
        tenant_id=tid,
        task_id=task.id,
        actor=user_a,
        actor_role=RoleName.MEMBER,
        updates={"status": "done"},
    )
    with pytest.raises(ForbiddenError):
        TaskService.update_task(
            tenant_id=tid,
            task_id=task.id,
            actor=user_b,
            actor_role=RoleName.MEMBER,
            updates={"title": "Stolen"},
        )

    comment = CommentService.create_comment(
        tenant_id=tid, actor=user_a, task_id=task.id, content="Hello"
    )
    CommentService.update_comment(
        tenant_id=tid,
        comment_id=comment.id,
        actor=user_a,
        actor_role=RoleName.MEMBER,
        content="Edited",
    )
    with pytest.raises(ForbiddenError):
        CommentService.update_comment(
            tenant_id=tid,
            comment_id=comment.id,
            actor=user_b,
            actor_role=RoleName.MEMBER,
            content="Nope",
        )
    CommentService.delete_comment(
        tenant_id=tid, comment_id=comment.id, actor=user_a, actor_role=RoleName.MEMBER
    )

    # REST detail/patch/delete
    assert api_client.get(f"/api/projects/{proj.id}/", **headers).status_code == 200
    assert (
        api_client.patch(
            f"/api/projects/{proj.id}/", {"name": "Beta"}, format="json", **headers
        ).status_code
        == 200
    )
    assert api_client.get(f"/api/tasks/{task.id}/", **headers).status_code == 200
    assert (
        api_client.patch(
            f"/api/tasks/{task.id}/", {"priority": "high"}, format="json", **headers
        ).status_code
        == 200
    )
    assert api_client.delete(f"/api/tasks/{task.id}/", **headers).status_code == 204

    # Billing endpoint
    assert api_client.get("/api/billing/", **headers).status_code == 200


@pytest.mark.django_db
def test_webhooks_crud_signing_delivery_and_email_tasks(api_client, tenant_a):
    headers = tenant_a["auth_headers"]
    tid = tenant_a["tenant"].id

    # Signature helper
    sig = sign_webhook_payload("whsec_x", "1700000000", b'{"ok":true}')
    assert sig.startswith("t=1700000000,v1=")

    # Reject unsafe SSRF URL on create
    bad = api_client.post(
        "/api/webhooks/",
        {"url": "https://127.0.0.1/hook", "events": ["project.created"]},
        format="json",
        **headers,
    )
    assert bad.status_code == 400

    # Mock DNS validation for safe public endpoint creation/delete
    with patch("apps.webhooks.services.validate_webhook_url", return_value=["93.184.216.34"]):
        ok = api_client.post(
            "/api/webhooks/",
            {"url": "https://hooks.example.com/teamflow", "events": ["project.created"]},
            format="json",
            **headers,
        )
    assert ok.status_code == 201
    ep_id = ok.json()["id"]
    assert api_client.get("/api/webhooks/", **headers).status_code == 200

    # Successful webhook delivery
    ep = WebhookEndpoint.objects.get(id=ep_id)
    delivery = WebhookDelivery.objects.create(
        tenant_id=tid,
        endpoint=ep,
        event="project.created",
        payload={"id": "1"},
        status=DeliveryStatus.PENDING,
    )
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.iter_bytes.return_value = [b"ok"]
    mock_resp.__enter__.return_value = mock_resp
    mock_resp.__exit__.return_value = False
    mock_client = MagicMock()
    mock_client.stream.return_value = mock_resp
    mock_client.__enter__.return_value = mock_client
    mock_client.__exit__.return_value = False

    with (
        patch("apps.webhooks.tasks.validate_webhook_url", return_value=["93.184.216.34"]),
        patch("apps.webhooks.tasks.httpx.Client", return_value=mock_client),
    ):
        res = deliver_webhook(delivery_id=str(delivery.id), tenant_id=str(tid))
    assert res["status"] == "succeeded"

    assert api_client.delete(f"/api/webhooks/{ep_id}/", **headers).status_code == 204

    # Email & Beat cleanup tasks
    assert (
        send_welcome_email(tenant_id=str(tid), email="a@b.com", full_name="A", workspace_name="WS")[
            "status"
        ]
        == "sent"
    )
    assert (
        send_invitation_email(
            tenant_id=str(tid), email="b@b.com", role_name="member", invite_token="tok"
        )["status"]
        == "sent"
    )

    inv_role = tenant_a["membership"].role
    Invitation.objects.create(
        tenant_id=tid,
        email="stale@b.com",
        role=inv_role,
        token_hash="stale-hash-123",
        expires_at=timezone.now() - timedelta(days=1),
    )
    assert cleanup_expired_invitations()["expired"] >= 1
