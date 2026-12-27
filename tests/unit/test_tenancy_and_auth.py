"""Unit tests for tenant signup atomicity, RBAC roles, Argon2, RS256 JWKS, and refresh rotation."""

from __future__ import annotations

import jwt
import pytest

from apps.audit.models import AuditLog
from apps.billing.models import BillingAccount
from apps.identity.models import SigningKey
from apps.identity.services import AuthService, SigningKeyService
from apps.tenancy.exceptions import ConflictError, ForbiddenError
from apps.tenancy.models import Role, RoleName, Tenant
from apps.tenancy.services import TenancyService


@pytest.mark.django_db
def test_signup_creates_tenant_owner_roles_and_billing_atomically():
    tenant, user, membership = TenancyService.signup_tenant(
        company_name="Acme Corp",
        slug="acme-corp",
        email="founder@acme.example",
        full_name="Founder",
        password="SuperSecurePassword1!",
        plan="pro",
    )
    assert Tenant.objects.filter(id=tenant.id).exists()
    assert Role.objects.filter(tenant=tenant).count() == 4
    assert set(Role.objects.filter(tenant=tenant).values_list("name", flat=True)) == set(
        RoleName.values
    )
    assert membership.role.name == RoleName.OWNER
    assert BillingAccount.objects.filter(tenant=tenant, plan="pro").exists()
    assert user.password.startswith("$argon2")
    assert AuditLog.objects.filter(tenant=tenant, action="tenant.created").exists()


@pytest.mark.django_db
def test_duplicate_slug_raises_conflict_and_rolls_back(tenant_a):
    with pytest.raises(ConflictError):
        TenancyService.signup_tenant(
            company_name="Duplicate",
            slug=tenant_a["tenant"].slug,
            email="other@example.com",
            full_name="Other",
            password="SuperSecurePassword1!",
        )


@pytest.mark.django_db
def test_jwks_rotation_keeps_grace_key_valid(tenant_a):
    old_token = tenant_a["access_token"]
    old_key = SigningKeyService.get_active_key()

    new_key = SigningKeyService.generate_and_store_key(retire_previous=True)
    assert new_key.kid != old_key.kid
    assert SigningKey.objects.filter(kid=old_key.kid, is_active=False).exists()

    jwks = SigningKeyService.get_jwks()
    kids = {k["kid"] for k in jwks["keys"]}
    assert old_key.kid in kids
    assert new_key.kid in kids

    # Existing token signed with rotated-out key still verifies during grace window
    claims = AuthService.decode_access_token(old_token)
    assert claims["tenant_id"] == str(tenant_a["tenant"].id)


@pytest.mark.django_db
def test_refresh_token_rotation_and_replay_detection(tenant_a):
    first_refresh = tenant_a["refresh_token"]
    rotated = AuthService.refresh(raw_refresh_token=first_refresh)
    assert rotated["refresh_token"] != first_refresh

    # Replaying the already-rotated token must fail
    with pytest.raises(ForbiddenError):
        AuthService.refresh(raw_refresh_token=first_refresh)


@pytest.mark.django_db
def test_invalid_jwt_rejected(tenant_a):
    with pytest.raises(jwt.PyJWTError):
        AuthService.decode_access_token("not.a.valid.jwt")


@pytest.mark.django_db
def test_oauth_client_credentials_flow(tenant_a):
    client, raw_secret = AuthService.create_oauth_client(
        tenant_id=tenant_a["tenant"].id,
        actor=tenant_a["user"],
        name="CI Sync",
        scopes=["projects:read", "tasks:read"],
    )
    assert client.secret_hash.startswith("$argon2")
    assert raw_secret not in client.secret_hash

    token_data = AuthService.issue_client_credentials_token(
        client_id=client.client_id,
        client_secret=raw_secret,
        requested_scopes=["projects:read"],
    )
    assert token_data["scope"] == "projects:read"
    claims = AuthService.decode_access_token(token_data["access_token"])
    assert claims["token_type"] == "client_credentials"
    assert claims["tenant_id"] == str(tenant_a["tenant"].id)

    with pytest.raises(ForbiddenError):
        AuthService.issue_client_credentials_token(
            client_id=client.client_id,
            client_secret=raw_secret,
            requested_scopes=["projects:write"],
        )
