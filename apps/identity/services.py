"""RS256 key generation, JWKS formatting, JWT signing/verification, and OAuth client management."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit.services import AuditService
from apps.identity.models import OAuthClient, RefreshToken, SigningKey, User
from apps.tenancy.exceptions import ConflictError, DomainError, ForbiddenError
from apps.tenancy.models import Membership, Tenant
from apps.tenancy.rls import tenant_db_context

_argon2 = PasswordHasher()

SUPPORTED_OAUTH_SCOPES: frozenset[str] = frozenset(
    {
        "projects:read",
        "projects:write",
        "tasks:read",
        "tasks:write",
        "comments:read",
        "comments:write",
    }
)


def _int_to_b64url(value: int) -> str:
    byte_length = (value.bit_length() + 7) // 8
    raw = value.to_bytes(byte_length, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SigningKeyService:
    """Manages RS256 signing keys and JWKS documents for zero-downtime key rotation."""

    @staticmethod
    def generate_and_store_key(retire_previous: bool = False) -> SigningKey:
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")
        public_numbers = private_key.public_key().public_numbers()
        kid = f"tf-{secrets.token_hex(8)}"
        public_jwk = {
            "kty": "RSA",
            "use": "sig",
            "alg": "RS256",
            "kid": kid,
            "n": _int_to_b64url(public_numbers.n),
            "e": _int_to_b64url(public_numbers.e),
        }
        with transaction.atomic():
            if retire_previous:
                SigningKey.objects.filter(is_active=True).update(
                    is_active=False,
                    retired_at=timezone.now(),
                )
            return SigningKey.objects.create(
                kid=kid,
                algorithm="RS256",
                public_jwk=public_jwk,
                private_key_pem=private_pem,
                is_active=True,
            )

    @classmethod
    def get_active_key(cls) -> SigningKey:
        key = SigningKey.objects.filter(is_active=True).order_by("-created_at").first()
        if key is None:
            key = cls.generate_and_store_key(retire_previous=False)
        return key

    @classmethod
    def get_jwks(cls) -> dict[str, list[dict[str, Any]]]:
        # Expose active key plus recently retired keys (grace window) for zero-downtime rotation
        grace_cutoff = timezone.now() - timedelta(days=2)
        keys = list(
            SigningKey.objects.filter(is_active=True)
            | SigningKey.objects.filter(retired_at__gte=grace_cutoff)
        )
        if not keys:
            keys = [cls.get_active_key()]
        return {"keys": [k.public_jwk for k in keys]}


class AuthService:
    @staticmethod
    def _build_access_token(
        *,
        subject: str,
        tenant_id: str,
        role_name: str,
        scopes: list[str],
        email: str | None = None,
        token_type: str = "user",  # noqa: S107
    ) -> tuple[str, int]:
        signing_key = SigningKeyService.get_active_key()
        now = datetime.now(UTC)
        ttl = settings.JWT_ACCESS_TTL_SECONDS
        claims: dict[str, Any] = {
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
            "sub": subject,
            "tenant_id": tenant_id,
            "role": role_name,
            "scopes": scopes,
            "token_type": token_type,
            "jti": str(uuid.uuid4()),
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        }
        if email:
            claims["email"] = email
        token = jwt.encode(
            claims,
            signing_key.private_key_pem,
            algorithm="RS256",
            headers={"kid": signing_key.kid},
        )
        return token, ttl

    @classmethod
    def issue_token_pair(
        cls,
        *,
        user: User,
        tenant: Tenant,
        role_name: str,
        scopes: list[str],
        family_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        access_token, ttl = cls._build_access_token(
            subject=str(user.id),
            tenant_id=str(tenant.id),
            role_name=role_name,
            scopes=scopes,
            email=user.email,
            token_type="user",
        )
        raw_refresh = secrets.token_urlsafe(48)
        RefreshToken.objects.create(
            user=user,
            tenant=tenant,
            token_hash=_hash_token(raw_refresh),
            family_id=family_id or uuid.uuid4(),
            expires_at=timezone.now() + timedelta(seconds=settings.JWT_REFRESH_TTL_SECONDS),
        )
        return {
            "access_token": access_token,
            "refresh_token": raw_refresh,
            "token_type": "Bearer",
            "expires_in": ttl,
        }

    @classmethod
    def decode_access_token(cls, token: str) -> dict[str, Any]:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if not kid:
            raise jwt.InvalidTokenError("Missing key ID (kid).")
        key = SigningKey.objects.filter(kid=kid).first()
        if key is None:
            raise jwt.InvalidTokenError("Unknown signing key ID.")
        public_key = jwt.algorithms.RSAAlgorithm.from_jwk(key.public_jwk)
        return jwt.decode(
            token,
            public_key,  # type: ignore[arg-type]
            algorithms=["RS256"],
            audience=settings.JWT_AUDIENCE,
            issuer=settings.JWT_ISSUER,
        )

    @staticmethod
    def _resolve_membership_for_auth(
        user_id: uuid.UUID,
        tenant_slug: str | None = None,
    ) -> tuple[Tenant, Membership] | None:
        """Resolve an active membership under forced PostgreSQL RLS via SECURITY DEFINER."""
        from django.db import connection

        if connection.vendor == "postgresql":
            try:
                with transaction.atomic(), connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT membership_id, tenant_id FROM resolve_user_membership(%s, %s)",
                        [str(user_id), tenant_slug],
                    )
                    row = cursor.fetchone()
                if row is None:
                    return None
                membership_id, tenant_id = row
                with tenant_db_context(tenant_id):
                    membership = (
                        Membership.objects.select_related("tenant", "role")
                        .filter(id=membership_id, is_active=True)
                        .first()
                    )
                    if membership is None:
                        return None
                    return membership.tenant, membership
            except Exception:
                # Fallback for non-RLS owner/test environments
                import logging

                logging.getLogger(__name__).debug(
                    "resolve_user_membership RPC unavailable; using ORM fallback"
                )

        memberships_qs = Membership.objects.select_related("tenant", "role").filter(
            user_id=user_id, is_active=True, tenant__is_active=True
        )
        if tenant_slug:
            membership = memberships_qs.filter(tenant__slug=tenant_slug).first()
        else:
            membership = memberships_qs.order_by("created_at").first()
        if membership is None:
            return None
        return membership.tenant, membership

    @classmethod
    def login(
        cls,
        *,
        email: str,
        password: str,
        tenant_slug: str | None = None,
        ip_address: str | None = None,
    ) -> tuple[User, Tenant, Membership, dict[str, Any]]:
        normalized = email.strip().lower()
        user = User.objects.filter(email=normalized, is_active=True).first()
        resolved = cls._resolve_membership_for_auth(user.id, tenant_slug) if user else None

        if user is None or not user.check_password(password):
            if user is not None and resolved is not None:
                tenant_hint, _ = resolved
                with tenant_db_context(tenant_hint.id):
                    AuditService.record(
                        tenant_id=tenant_hint.id,
                        actor_id=user.id,
                        action="auth.login_failed",
                        resource_type="user",
                        resource_id=user.id,
                        ip_address=ip_address,
                        metadata={"reason": "invalid_password"},
                    )
            raise ForbiddenError("Invalid email or password.")

        if resolved is None:
            raise ForbiddenError("No active workspace membership found for this user.")

        tenant, membership = resolved
        tokens = cls.issue_token_pair(
            user=user,
            tenant=tenant,
            role_name=membership.role.name,
            scopes=membership.role.permissions,
        )
        with tenant_db_context(tenant.id):
            AuditService.record(
                tenant_id=tenant.id,
                actor_id=user.id,
                action="auth.login_succeeded",
                resource_type="user",
                resource_id=user.id,
                ip_address=ip_address,
                metadata={"role": membership.role.name},
            )
        return user, tenant, membership, tokens

    @classmethod
    def refresh(cls, *, raw_refresh_token: str) -> dict[str, Any]:
        token_hash = _hash_token(raw_refresh_token)
        stored = (
            RefreshToken.objects.select_related("user", "tenant")
            .filter(token_hash=token_hash)
            .first()
        )
        if stored is None:
            raise ForbiddenError("Invalid refresh token.")

        if stored.revoked_at is not None:
            # Reuse detection: revoke entire token family on replay attempt
            RefreshToken.objects.filter(family_id=stored.family_id, revoked_at__isnull=True).update(
                revoked_at=timezone.now()
            )
            raise ForbiddenError("Refresh token has been revoked (reuse detected).")

        if stored.expires_at < timezone.now():
            raise ForbiddenError("Refresh token has expired.")

        with tenant_db_context(stored.tenant_id):
            membership = (
                Membership.objects.select_related("role")
                .filter(user=stored.user, tenant=stored.tenant, is_active=True)
                .first()
            )
            if membership is None:
                raise ForbiddenError("Membership is no longer active.")
            role_name = membership.role.name
            scopes = membership.role.permissions

        with transaction.atomic():
            stored.revoked_at = timezone.now()
            stored.save(update_fields=["revoked_at"])
            return cls.issue_token_pair(
                user=stored.user,
                tenant=stored.tenant,
                role_name=role_name,
                scopes=scopes,
                family_id=stored.family_id,
            )

    @staticmethod
    def logout(
        *,
        raw_refresh_token: str,
        actor: User | None = None,
        tenant_id: str | uuid.UUID | None = None,
        ip_address: str | None = None,
    ) -> None:
        token_hash = _hash_token(raw_refresh_token)
        stored = RefreshToken.objects.filter(token_hash=token_hash).first()
        if stored is not None and stored.revoked_at is None:
            stored.revoked_at = timezone.now()
            stored.save(update_fields=["revoked_at"])
            target_tenant = tenant_id or stored.tenant_id
            with tenant_db_context(target_tenant):
                AuditService.record(
                    tenant_id=target_tenant,
                    actor_id=actor.id if actor else stored.user_id,
                    action="auth.logout",
                    resource_type="user",
                    resource_id=actor.id if actor else stored.user_id,
                    ip_address=ip_address,
                    metadata={},
                )

    @staticmethod
    def create_oauth_client(
        *,
        tenant_id: str | uuid.UUID,
        actor: User,
        name: str,
        scopes: list[str],
        ip_address: str | None = None,
    ) -> tuple[OAuthClient, str]:
        invalid = set(scopes) - SUPPORTED_OAUTH_SCOPES
        if invalid:
            raise DomainError(f"Unsupported scopes: {', '.join(sorted(invalid))}")
        if not scopes:
            raise DomainError("At least one scope must be requested.")

        client_id = f"tfc_{secrets.token_urlsafe(16)}"
        raw_secret = f"tfs_{secrets.token_urlsafe(32)}"
        secret_hash = _argon2.hash(raw_secret)

        with tenant_db_context(tenant_id):
            if OAuthClient.objects.filter(client_id=client_id).exists():
                raise ConflictError("Generated client_id collision; please retry.")
            client = OAuthClient.objects.create(
                tenant_id=tenant_id,
                name=name.strip(),
                client_id=client_id,
                secret_hash=secret_hash,
                scopes=sorted(set(scopes)),
                created_by=actor,
            )
            AuditService.record(
                tenant_id=tenant_id,
                actor_id=actor.id,
                action="oauth_client.created",
                resource_type="oauth_client",
                resource_id=client.id,
                ip_address=ip_address,
                metadata={"client_id": client_id, "scopes": client.scopes},
            )
        return client, raw_secret

    @classmethod
    def issue_client_credentials_token(
        cls,
        *,
        client_id: str,
        client_secret: str,
        requested_scopes: list[str] | None = None,
    ) -> dict[str, Any]:
        client = OAuthClient.objects.filter(client_id=client_id, is_active=True).first()
        if client is None:
            raise ForbiddenError("Invalid client credentials.")
        try:
            _argon2.verify(client.secret_hash, client_secret)
        except VerifyMismatchError as exc:
            raise ForbiddenError("Invalid client credentials.") from exc

        allowed = set(client.scopes)
        if requested_scopes:
            if not set(requested_scopes).issubset(allowed):
                raise ForbiddenError("Requested scope exceeds client grant.")
            granted = sorted(set(requested_scopes))
        else:
            granted = sorted(allowed)

        access_token, ttl = cls._build_access_token(
            subject=client.client_id,
            tenant_id=str(client.tenant_id),
            role_name="integration",
            scopes=granted,
            token_type="client_credentials",
        )
        return {
            "access_token": access_token,
            "token_type": "Bearer",
            "expires_in": ttl,
            "scope": " ".join(granted),
        }
