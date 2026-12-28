"""Identity models: User, SigningKey (JWKS), RefreshToken, and OAuthClient."""

from __future__ import annotations

import uuid
from typing import ClassVar

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models

from apps.tenancy.models import TenantScopedModel


class UserManager(BaseUserManager["User"]):
    def create_user(
        self,
        email: str,
        password: str | None = None,
        full_name: str = "",
        **extra_fields,
    ) -> User:
        if not email:
            raise ValueError("Users must have an email address.")
        normalized = self.normalize_email(email).lower()
        user = self.model(email=normalized, full_name=full_name, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(
        self,
        email: str,
        password: str,
        full_name: str = "Admin",
        **extra_fields,
    ) -> User:
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)
        return self.create_user(email=email, password=password, full_name=full_name, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Global identity record hashed with Argon2; tenant roles live on Membership."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, db_index=True)
    full_name = models.CharField(max_length=150, blank=True, default="")
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    objects: UserManager = UserManager()

    class Meta:
        db_table = "users"
        ordering = ["-date_joined"]

    def __str__(self) -> str:
        return self.email


class SigningKey(models.Model):
    """RSA signing key pair exposed via JWKS for RS256 verification and zero-downtime rotation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    kid = models.CharField(max_length=64, unique=True)
    algorithm = models.CharField(max_length=16, default="RS256")
    public_jwk = models.JSONField()
    private_key_pem = models.TextField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    retired_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "signing_keys"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"SigningKey({self.kid}, active={self.is_active})"


class RefreshToken(models.Model):
    """Opaque hashed refresh token supporting rotation and revocation."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="refresh_tokens",
    )
    tenant = models.ForeignKey(
        "tenancy.Tenant",
        on_delete=models.CASCADE,
        related_name="refresh_tokens",
    )
    token_hash = models.CharField(max_length=128, unique=True)
    family_id = models.UUIDField(default=uuid.uuid4, db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "refresh_tokens"
        indexes = [
            models.Index(fields=["user", "tenant", "revoked_at"], name="idx_refresh_lookup"),
        ]


class OAuthClient(TenantScopedModel):
    """Tenant-scoped OAuth2 client-credentials record for FastAPI Public API integrations."""

    name = models.CharField(max_length=120)
    client_id = models.CharField(max_length=80, unique=True, db_index=True)
    secret_hash = models.CharField(max_length=255)
    scopes = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_oauth_clients",
    )

    class Meta:
        db_table = "oauth_clients"

    def __str__(self) -> str:
        return f"OAuthClient({self.client_id}, tenant={self.tenant_id})"
