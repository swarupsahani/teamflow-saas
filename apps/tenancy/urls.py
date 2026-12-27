from __future__ import annotations

from django.urls import path

from apps.tenancy.views import (
    CurrentTenantView,
    DashboardStatsView,
    InvitationAcceptView,
    InvitationCreateView,
    MemberListView,
    MemberRoleUpdateView,
    TenantSignupView,
)

urlpatterns = [
    path("auth/signup/", TenantSignupView.as_view(), name="tenant-signup"),
    path("tenants/current/", CurrentTenantView.as_view(), name="tenant-current"),
    path("invitations/", InvitationCreateView.as_view(), name="invitation-create"),
    path("invitations/accept/", InvitationAcceptView.as_view(), name="invitation-accept"),
    path("members/", MemberListView.as_view(), name="member-list"),
    path(
        "members/<uuid:membership_id>/role/",
        MemberRoleUpdateView.as_view(),
        name="member-role-update",
    ),
    path("dashboard/stats/", DashboardStatsView.as_view(), name="dashboard-stats"),
]
