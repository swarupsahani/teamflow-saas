"""Tenancy models: Tenant, Role, Membership, Invitation, and TenantScopedModel base."""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class TenantPlan(models.TextChoices):
    FREE = "free", "Free"
    PRO = "pro", "Pro"
    BUSINESS = "business", "Business"


class RoleName(models.TextChoices):
    OWNER = "owner", "Owner"
    ADMIN = "admin", "Admin"
    MEMBER = "member", "Member"
    READ_ONLY = "read-only", "Read-only"


class InvitationStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    ACCEPTED = "accepted", "Accepted"
    EXPIRED = "expired", "Expired"
    REVOKED = "revoked", "Revoked"


class Tenant(models.Model):
    """Represents a customer organization/workspace."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=120, unique=True)
    plan = models.CharField(
        max_length=20,
        choices=TenantPlan.choices,
        default=TenantPlan.FREE,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.slug})"


class TenantScopedModel(models.Model):
    """Abstract base for all shared-schema, RLS-protected tenant-owned tables."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        db_index=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Role(TenantScopedModel):
    """Tenant-scoped RBAC role (default: owner, admin, member, read-only)."""

    name = models.CharField(max_length=40, choices=RoleName.choices)
    description = models.CharField(max_length=255, blank=True, default="")
    permissions = models.JSONField(default=list)

    class Meta:
        db_table = "roles"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"], name="uniq_role_tenant_name"),
        ]

    def __str__(self) -> str:
        return f"{self.name}@{self.tenant_id}"


class Membership(TenantScopedModel):
    """Associates a User with a Tenant and a Role."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="memberships",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "memberships"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "user"], name="uniq_membership_tenant_user"),
        ]
        indexes = [
            models.Index(fields=["tenant", "user", "is_active"], name="idx_membership_lookup"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} in {self.tenant_id} ({self.role.name})"


class Invitation(TenantScopedModel):
    """Pending workspace invitation sent asynchronously via Celery."""

    email = models.EmailField()
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="invitations")
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="sent_invitations",
    )
    token_hash = models.CharField(max_length=128, unique=True)
    status = models.CharField(
        max_length=20,
        choices=InvitationStatus.choices,
        default=InvitationStatus.PENDING,
    )
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "invitations"
        indexes = [
            models.Index(fields=["tenant", "status", "expires_at"], name="idx_invitation_status"),
        ]

    def __str__(self) -> str:
        return f"Invite({self.email} -> {self.tenant_id}, {self.status})"
