"""Shared pytest fixtures for Django, DRF, FastAPI, and PostgreSQL RLS testing."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.identity.services import AuthService
from apps.tenancy.services import TenancyService


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def tenant_a(db):
    tenant, user, membership = TenancyService.signup_tenant(
        company_name="KIIT Software Solutions",
        slug="kiit-test",
        email="owner-a@kiit-test.example",
        full_name="Owner A",
        password="StrongPassword123!",
        plan="pro",
    )
    tokens = AuthService.issue_token_pair(
        user=user,
        tenant=tenant,
        role_name=membership.role.name,
        scopes=membership.role.permissions,
    )
    return {
        "tenant": tenant,
        "user": user,
        "membership": membership,
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "auth_headers": {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"},
    }


@pytest.fixture
def tenant_b(db):
    tenant, user, membership = TenancyService.signup_tenant(
        company_name="Odisha Tech Solutions",
        slug="odisha-test",
        email="owner-b@odisha-test.example",
        full_name="Owner B",
        password="StrongPassword123!",
        plan="free",
    )
    tokens = AuthService.issue_token_pair(
        user=user,
        tenant=tenant,
        role_name=membership.role.name,
        scopes=membership.role.permissions,
    )
    return {
        "tenant": tenant,
        "user": user,
        "membership": membership,
        "access_token": tokens["access_token"],
        "refresh_token": tokens["refresh_token"],
        "auth_headers": {"HTTP_AUTHORIZATION": f"Bearer {tokens['access_token']}"},
    }
