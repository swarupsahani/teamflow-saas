"""Management command to rotate RS256 JWKS signing keys cleanly."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from apps.identity.services import SigningKeyService


class Command(BaseCommand):
    help = "Generate a new active RS256 signing key and retire previous active keys (grace period preserved in JWKS)."

    def handle(self, *args, **options) -> None:
        key = SigningKeyService.generate_and_store_key(retire_previous=True)
        self.stdout.write(self.style.SUCCESS(f"Rotated signing key. Active kid={key.kid}"))
