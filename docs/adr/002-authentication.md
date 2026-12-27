# ADR 002 — RS256 JWT Authentication, JWKS Rotation, and OAuth2 Client Credentials

- **Status:** Accepted
- **Date:** 2026-12-27

## Context

TeamFlow SaaS runs two backend services (Django + DRF and FastAPI) sharing identity without coupling FastAPI to Django's session table or distributing a symmetric HMAC signing secret to every consumer.

## Decision

1. **Password hashing:** `Argon2PasswordHasher` (`argon2-cffi`) for both user passwords and OAuth2 `client_secret` hashes.
2. **Asymmetric RS256 JWTs:** Django owns the RSA private keys inside the `signing_keys` table (with a `kid` header) and publishes public keys at `GET /api/auth/jwks/`.
3. **Zero-downtime key rotation:** `python manage.py rotate_signing_key` generates a new active key and retires previous keys while keeping retired keys in JWKS for a 48-hour grace window. FastAPI caches JWKS with a 300s TTL and refreshes immediately if it encounters an unknown `kid`.
4. **Short-lived access tokens + refresh rotation:** Access tokens expire in 15 minutes (`900s`). Refresh tokens are stored SHA-256 hashed in `refresh_tokens`, rotated on every exchange, and grouped by `family_id`. Replaying a revoked refresh token immediately revokes the entire family.
5. **OAuth2 client credentials:** Integrations authenticate at `POST /api/v1/oauth/token` using `client_id` and `client_secret` to obtain scoped RS256 tokens (`projects:read`, `projects:write`, `tasks:read`, `tasks:write`, `comments:read`, `comments:write`).

## Consequences

- **Positive:** FastAPI verifies tokens locally using public keys, no shared secret sprawl, safe key rotation, blast-radius containment on leaked access tokens.
- **Trade-off:** Immediate revocation of an already-issued access token relies on the short 15-minute TTL.
