"""DRF serializers for tenancy endpoints."""

from __future__ import annotations

from rest_framework import serializers

from apps.tenancy.models import Invitation, Membership, Role, RoleName, Tenant, TenantPlan


class TenantSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tenant
        fields = ["id", "name", "slug", "plan", "is_active", "created_at"]
        read_only_fields = fields


class TenantSignupSerializer(serializers.Serializer):
    company_name = serializers.CharField(max_length=150)
    slug = serializers.SlugField(max_length=120, required=False, allow_blank=True)
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    password = serializers.CharField(min_length=10, write_only=True)
    plan = serializers.ChoiceField(choices=TenantPlan.choices, default=TenantPlan.FREE)


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "name", "description", "permissions"]
        read_only_fields = fields


class MembershipSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    role = serializers.CharField(source="role.name", read_only=True)

    class Meta:
        model = Membership
        fields = ["id", "user_id", "email", "full_name", "role", "is_active", "created_at"]
        read_only_fields = fields


class RoleChangeSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=RoleName.choices)


class InvitationCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=RoleName.choices, default=RoleName.MEMBER)


class InvitationSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source="role.name", read_only=True)

    class Meta:
        model = Invitation
        fields = ["id", "email", "role", "status", "expires_at", "created_at"]
        read_only_fields = fields


class InvitationAcceptSerializer(serializers.Serializer):
    token = serializers.CharField()
    full_name = serializers.CharField(max_length=150)
    password = serializers.CharField(min_length=10, write_only=True)
