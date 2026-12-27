"""RBAC permission matrix, default role definitions, and DRF permission classes."""

from __future__ import annotations

from typing import Any

from rest_framework.permissions import BasePermission
from rest_framework.request import Request

from apps.tenancy.models import RoleName

ALL_PERMISSIONS: tuple[str, ...] = (
    "projects:read",
    "projects:write",
    "projects:delete",
    "tasks:read",
    "tasks:write",
    "tasks:delete",
    "comments:read",
    "comments:write",
    "comments:delete",
    "members:read",
    "members:invite",
    "members:manage_roles",
    "members:remove",
    "billing:read",
    "billing:manage",
    "audit:read",
    "integrations:manage",
    "webhooks:manage",
    "dashboard:read",
)

ROLE_PERMISSIONS: dict[str, list[str]] = {
    RoleName.OWNER: list(ALL_PERMISSIONS),
    RoleName.ADMIN: [p for p in ALL_PERMISSIONS if p != "billing:manage"],
    RoleName.MEMBER: [
        "projects:read",
        "tasks:read",
        "tasks:write",
        "comments:read",
        "comments:write",
        "members:read",
        "dashboard:read",
    ],
    RoleName.READ_ONLY: [
        "projects:read",
        "tasks:read",
        "comments:read",
        "members:read",
        "dashboard:read",
    ],
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    RoleName.OWNER: "Full workspace access including billing and ownership controls.",
    RoleName.ADMIN: "Manage projects, tasks, members, roles, integrations, and webhooks.",
    RoleName.MEMBER: "View projects and create/update tasks and comments.",
    RoleName.READ_ONLY: "Read-only access to workspace resources.",
}


def role_has_permission(role_name: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role_name, [])


def get_auth_context(request: Request) -> dict[str, Any]:
    auth = getattr(request, "auth", None)
    if isinstance(auth, dict):
        return auth
    return {}


class HasTenantContext(BasePermission):
    """Require an authenticated JWT carrying a valid tenant_id and role."""

    message = "Valid tenant context is required."

    def has_permission(self, request: Request, view: Any) -> bool:
        if not request.user or not request.user.is_authenticated:
            return False
        ctx = get_auth_context(request)
        return bool(ctx.get("tenant_id") and ctx.get("role"))


def require_permission(permission: str) -> type[BasePermission]:
    """Factory returning a DRF permission class enforcing `permission`."""

    class _Permission(HasTenantContext):
        message = f"Missing required permission: {permission}"

        def has_permission(self, request: Request, view: Any) -> bool:
            if not super().has_permission(request, view):
                return False
            ctx = get_auth_context(request)
            role_name = str(ctx.get("role", ""))
            scopes = ctx.get("scopes", [])
            return role_has_permission(role_name, permission) or permission in scopes

    _Permission.__name__ = f"HasPermission_{permission.replace(':', '_')}"
    return _Permission
