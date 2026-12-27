"""Repository layer for Tenant, Role, Membership, and Invitation."""

from __future__ import annotations

import uuid

from django.db.models import QuerySet
from django.utils import timezone

from apps.tenancy.models import Invitation, InvitationStatus, Membership, Role, Tenant


class TenantRepository:
    @staticmethod
    def get_by_id(tenant_id: str | uuid.UUID) -> Tenant | None:
        return Tenant.objects.filter(id=tenant_id).first()

    @staticmethod
    def slug_exists(slug: str) -> bool:
        return Tenant.objects.filter(slug=slug).exists()

    @staticmethod
    def create(*, name: str, slug: str, plan: str = "free") -> Tenant:
        return Tenant.objects.create(name=name, slug=slug, plan=plan)


class RoleRepository:
    @staticmethod
    def get_by_name(tenant_id: str | uuid.UUID, name: str) -> Role | None:
        return Role.objects.filter(tenant_id=tenant_id, name=name).first()

    @staticmethod
    def list_for_tenant(tenant_id: str | uuid.UUID) -> QuerySet[Role]:
        return Role.objects.filter(tenant_id=tenant_id).order_by("name")

    @staticmethod
    def create(*, tenant: Tenant, name: str, description: str, permissions: list[str]) -> Role:
        return Role.objects.create(
            tenant=tenant,
            name=name,
            description=description,
            permissions=permissions,
        )


class MembershipRepository:
    @staticmethod
    def get_for_user(tenant_id: str | uuid.UUID, user_id: str | uuid.UUID) -> Membership | None:
        return (
            Membership.objects.select_related("user", "role", "tenant")
            .filter(tenant_id=tenant_id, user_id=user_id, is_active=True)
            .first()
        )

    @staticmethod
    def get_by_id(tenant_id: str | uuid.UUID, membership_id: str | uuid.UUID) -> Membership | None:
        return (
            Membership.objects.select_related("user", "role", "tenant")
            .filter(tenant_id=tenant_id, id=membership_id)
            .first()
        )

    @staticmethod
    def list_for_tenant(tenant_id: str | uuid.UUID) -> QuerySet[Membership]:
        return (
            Membership.objects.select_related("user", "role")
            .filter(tenant_id=tenant_id)
            .order_by("created_at")
        )

    @staticmethod
    def create(*, tenant: Tenant, user, role: Role) -> Membership:
        return Membership.objects.create(tenant=tenant, user=user, role=role, is_active=True)


class InvitationRepository:
    @staticmethod
    def get_by_token_hash(token_hash: str) -> Invitation | None:
        return (
            Invitation.objects.select_related("tenant", "role")
            .filter(token_hash=token_hash)
            .first()
        )

    @staticmethod
    def create(
        *,
        tenant_id: str | uuid.UUID,
        email: str,
        role: Role,
        invited_by,
        token_hash: str,
        expires_at,
    ) -> Invitation:
        return Invitation.objects.create(
            tenant_id=tenant_id,
            email=email.lower(),
            role=role,
            invited_by=invited_by,
            token_hash=token_hash,
            expires_at=expires_at,
            status=InvitationStatus.PENDING,
        )

    @staticmethod
    def expire_stale() -> int:
        return Invitation.objects.filter(
            status=InvitationStatus.PENDING,
            expires_at__lt=timezone.now(),
        ).update(status=InvitationStatus.EXPIRED)
