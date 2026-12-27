"""DRF serializers for auth and OAuth2 client management."""

from __future__ import annotations

from rest_framework import serializers

from apps.identity.models import OAuthClient


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    tenant_slug = serializers.SlugField(required=False, allow_blank=True)


class RefreshSerializer(serializers.Serializer):
    refresh_token = serializers.CharField()


class LogoutSerializer(serializers.Serializer):
    refresh_token = serializers.CharField()


class OAuthClientCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    scopes = serializers.ListField(
        child=serializers.CharField(max_length=50),
        allow_empty=False,
    )


class OAuthClientSerializer(serializers.ModelSerializer):
    class Meta:
        model = OAuthClient
        fields = ["id", "name", "client_id", "scopes", "is_active", "created_at"]
        read_only_fields = fields
