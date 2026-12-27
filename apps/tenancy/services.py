"""Service layer for tenant signup, invitations, membership management, and dashboard stats."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from apps.audit.services import AuditService
from apps.billing.models import BillingAccount
from apps.comments.models import Comment
from apps.notifications.services import NotificationService
from apps.projects.models import Project, ProjectStatus
from apps.tasks.models import Task, TaskStatus
from apps.tenancy.cache import TenantDashboardCacheService
from apps.tenancy.exceptions import ConflictError, DomainError, ResourceNotFoundError
from apps.tenancy.models import Invitation, InvitationStatus, Membership, Role, RoleName, Tenant
from apps.tenancy.permissions import ROLE_DESCRIPTIONS, ROLE_PERMISSIONS
from apps.tenancy.repositories import (
    InvitationRepository,
    MembershipRepository,
    RoleRepository,
    TenantRepository,
)
from apps.tenancy.rls import set_tenant_context, tenant_db_context

User = get_user_model()


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class TenancyService:
    @staticmethod
    def create_default_roles(tenant: Tenant) -> dict[str, Role]:
        roles: dict[str, Role] = {}
        for role_name in RoleName.values:
            roles[role_name] = RoleRepository.create(
                tenant=tenant,
                name=role_name,
                description=ROLE_DESCRIPTIONS[role_name],
                permissions=ROLE_PERMISSIONS[role_name],
            )
        return roles

    @classmethod
    def signup_tenant(
        cls,
        *,
        company_name: str,
        slug: str | None,
        email: str,
        full_name: str,
        password: str,
        plan: str = "free",
        ip_address: str | None = None,
    ) -> tuple[Tenant, Any, Membership]:
        """Atomically create Tenant, owner User, default Roles, Membership, and BillingAccount."""
        normalized_email = email.strip().lower()
        tenant_slug = slugify(slug or company_name)
        if not tenant_slug:
            raise DomainError("Company name must produce a valid workspace slug.")
        if TenantRepository.slug_exists(tenant_slug):
            raise ConflictError(f"Workspace slug '{tenant_slug}' is already taken.")
        if User.objects.filter(email=normalized_email).exists():
            raise ConflictError("An account with this email already exists.")

        with transaction.atomic():
            tenant = TenantRepository.create(name=company_name.strip(), slug=tenant_slug, plan=plan)
            # Scope PostgreSQL RLS to the newly created tenant before inserting child records
            set_tenant_context(tenant.id)

            user = User.objects.create_user(
                email=normalized_email,
                password=password,
                full_name=full_name.strip(),
            )
            roles = cls.create_default_roles(tenant)
            owner_role = roles[RoleName.OWNER]
            membership = MembershipRepository.create(tenant=tenant, user=user, role=owner_role)
            BillingAccount.objects.create(tenant=tenant, plan=plan, status="active")

            AuditService.record(
                tenant_id=tenant.id,
                actor_id=user.id,
                action="tenant.created",
                resource_type="tenant",
                resource_id=tenant.id,
                ip_address=ip_address,
                metadata={"slug": tenant.slug, "plan": plan},
            )

            from apps.tenancy.tasks import send_welcome_email

            transaction.on_commit(
                lambda: send_welcome_email.delay(
                    tenant_id=str(tenant.id),
                    email=normalized_email,
                    full_name=user.full_name,
                    workspace_name=tenant.name,
                )
            )

        return tenant, user, membership

    @staticmethod
    def invite_member(
        *,
        tenant_id: str | uuid.UUID,
        actor,
        email: str,
        role_name: str,
        ip_address: str | None = None,
    ) -> tuple[Invitation, str]:
        with tenant_db_context(tenant_id):
            role = RoleRepository.get_by_name(tenant_id, role_name)
            if role is None:
                raise ResourceNotFoundError(f"Role '{role_name}' does not exist in workspace.")
            if role.name == RoleName.OWNER:
                raise DomainError("Cannot invite a user directly as owner.")

            raw_token = secrets.token_urlsafe(32)
            invitation = InvitationRepository.create(
                tenant_id=tenant_id,
                email=email.strip().lower(),
                role=role,
                invited_by=actor,
                token_hash=_hash_token(raw_token),
                expires_at=timezone.now() + timedelta(days=7),
            )
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id,
                action="invitation.created",
                resource_type="invitation",
                resource_id=invitation.id,
                ip_address=ip_address,
                metadata={"email": invitation.email, "role": role.name},
            )

            from apps.tenancy.tasks import send_invitation_email

            tid = str(tenant_id)
            inv_email = invitation.email
            inv_role = role.name
            transaction.on_commit(
                lambda: send_invitation_email.delay(
                    tenant_id=tid,
                    email=inv_email,
                    role_name=inv_role,
                    invite_token=raw_token,
                )
            )

        return invitation, raw_token

    @staticmethod
    def accept_invitation(
        *,
        raw_token: str,
        full_name: str,
        password: str,
        ip_address: str | None = None,
    ) -> tuple[Tenant, Any, Membership]:
        token_hash = _hash_token(raw_token)
        # Resolve tenant_id via SECURITY DEFINER helper so forced RLS never exposes other rows
        from django.db import connection

        invitation_tenant_id = None
        if connection.vendor == "postgresql":
            try:
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT invitation_id, tenant_id FROM resolve_invitation_by_hash(%s)",
                        [token_hash],
                    )
                    row = cursor.fetchone()
                if row is not None:
                    invitation_tenant_id = row[1]
            except Exception:
                import logging

                logging.getLogger(__name__).debug(
                    "resolve_invitation_by_hash RPC unavailable; using ORM fallback"
                )

        if invitation_tenant_id is not None:
            with tenant_db_context(invitation_tenant_id):
                invitation = InvitationRepository.get_by_token_hash(token_hash)
        else:
            invitation = InvitationRepository.get_by_token_hash(token_hash)
        if invitation is None:
            raise ResourceNotFoundError("Invitation token not found.")
        if invitation.status != InvitationStatus.PENDING:
            raise ConflictError(f"Invitation is no longer active (status: {invitation.status}).")
        if invitation.expires_at < timezone.now():
            raise DomainError("Invitation token has expired.")

        with tenant_db_context(invitation.tenant_id):
            user = User.objects.filter(email=invitation.email).first()
            if user is None:
                user = User.objects.create_user(
                    email=invitation.email,
                    password=password,
                    full_name=full_name.strip(),
                )
            existing = MembershipRepository.get_for_user(invitation.tenant_id, user.id)
            if existing is not None:
                raise ConflictError("User is already a member of this workspace.")

            membership = MembershipRepository.create(
                tenant=invitation.tenant,
                user=user,
                role=invitation.role,
            )
            invitation.status = InvitationStatus.ACCEPTED
            invitation.accepted_at = timezone.now()
            invitation.save(update_fields=["status", "accepted_at", "updated_at"])

            AuditService.record(
                tenant_id=invitation.tenant_id,
                actor_id=user.id,
                action="member.joined",
                resource_type="membership",
                resource_id=membership.id,
                ip_address=ip_address,
                metadata={"role": invitation.role.name},
            )
            NotificationService.broadcast_event(
                tenant_id=invitation.tenant_id,
                event="member.joined",
                data={"user_id": str(user.id), "email": user.email, "role": invitation.role.name},
            )
            TenantDashboardCacheService.invalidate_on_commit(invitation.tenant_id)

        return invitation.tenant, user, membership

    @staticmethod
    def change_member_role(
        *,
        tenant_id: str | uuid.UUID,
        actor,
        membership_id: str | uuid.UUID,
        new_role_name: str,
        ip_address: str | None = None,
    ) -> Membership:
        with tenant_db_context(tenant_id):
            membership = MembershipRepository.get_by_id(tenant_id, membership_id)
            if membership is None:
                raise ResourceNotFoundError("Member not found in this workspace.")

            new_role = RoleRepository.get_by_name(tenant_id, new_role_name)
            if new_role is None:
                raise ResourceNotFoundError(f"Role '{new_role_name}' not found.")

            old_role_name = membership.role.name
            if old_role_name == RoleName.OWNER and new_role_name != RoleName.OWNER:
                owner_count = Membership.objects.filter(
                    tenant_id=tenant_id,
                    role__name=RoleName.OWNER,
                    is_active=True,
                ).count()
                if owner_count <= 1:
                    raise DomainError("Cannot demote the last remaining owner.")

            membership.role = new_role
            membership.save(update_fields=["role", "updated_at"])

            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id,
                action="member.role_changed",
                resource_type="membership",
                resource_id=membership.id,
                ip_address=ip_address,
                metadata={
                    "target_user_id": str(membership.user_id),
                    "old_role": old_role_name,
                    "new_role": new_role_name,
                },
            )
            NotificationService.broadcast_event(
                tenant_id=tenant_id,
                event="member.role_changed",
                data={
                    "membership_id": str(membership.id),
                    "user_id": str(membership.user_id),
                    "old_role": old_role_name,
                    "new_role": new_role_name,
                },
            )

        return membership

    @staticmethod
    def get_dashboard_stats(tenant_id: str | uuid.UUID) -> tuple[dict[str, Any], bool]:
        def _load() -> dict[str, Any]:
            with tenant_db_context(tenant_id):
                return {
                    "tenant_id": str(tenant_id),
                    "projects_total": Project.objects.filter(tenant_id=tenant_id).count(),
                    "projects_active": Project.objects.filter(
                        tenant_id=tenant_id, status=ProjectStatus.ACTIVE
                    ).count(),
                    "tasks_total": Task.objects.filter(tenant_id=tenant_id).count(),
                    "tasks_open": Task.objects.filter(
                        tenant_id=tenant_id, status=TaskStatus.OPEN
                    ).count(),
                    "tasks_done": Task.objects.filter(
                        tenant_id=tenant_id, status=TaskStatus.DONE
                    ).count(),
                    "comments_total": Comment.objects.filter(tenant_id=tenant_id).count(),
                    "members_total": Membership.objects.filter(
                        tenant_id=tenant_id, is_active=True
                    ).count(),
                    "generated_at": timezone.now().isoformat(),
                }

        return TenantDashboardCacheService.get_or_compute(tenant_id, _load)
