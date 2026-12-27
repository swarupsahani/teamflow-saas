"""Unit tests for SSRF protection, signed keyset cursors, and secret log redaction."""

from __future__ import annotations

import pytest

from apps.tenancy.pagination import InvalidCursorError, decode_cursor, encode_cursor
from apps.webhooks.ssrf import UnsafeWebhookURLError, validate_webhook_url
from config.observability import redact_sensitive_fields


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/hook",
        "https://localhost/hook",
        "https://127.0.0.1/hook",
        "https://10.0.0.5/hook",
        "https://172.16.0.1/hook",
        "https://192.168.1.10/hook",
        "https://169.254.169.254/latest/meta-data/",
        "https://metadata.google.internal/computeMetadata/v1/",
        "https://[::1]/hook",
        "https://user:pass@example.com/hook",
        "https://service.local/hook",
    ],
)
def test_ssrf_blocks_unsafe_webhook_urls(url: str):
    with pytest.raises(UnsafeWebhookURLError):
        validate_webhook_url(url, allow_http=False)


def test_cursor_roundtrip_and_tamper_rejection():
    cursor = encode_cursor("created_at", "2026-12-27T10:00:00+00:00", "abc-123")
    val, item_id = decode_cursor(cursor, "created_at")
    assert val == "2026-12-27T10:00:00+00:00"
    assert item_id == "abc-123"

    # Tampered signature
    with pytest.raises(InvalidCursorError):
        decode_cursor(cursor[:-2] + "zz", "created_at")

    # Sort field mismatch
    with pytest.raises(InvalidCursorError):
        decode_cursor(cursor, "name")


def test_log_redaction_strips_secrets():
    payload = {
        "event": "login",
        "password": "my-secret-password",
        "client_secret": "tfs_supersecret",
        "nested": {"authorization": "Bearer eyJ...", "safe": "ok"},
    }
    redacted = redact_sensitive_fields(None, "info", payload)
    assert redacted["password"] == "[REDACTED]"
    assert redacted["client_secret"] == "[REDACTED]"
    assert redacted["nested"]["authorization"] == "[REDACTED]"
    assert redacted["nested"]["safe"] == "ok"
