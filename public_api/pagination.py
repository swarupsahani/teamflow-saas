"""Signed opaque keyset cursor pagination matching Django's format."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

from fastapi import HTTPException, status

from public_api.config import get_settings


def _sign(payload_b64: str) -> str:
    secret = get_settings().cursor_signing_secret.encode("utf-8")
    return hmac.new(secret, payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()


def encode_cursor(sort_field: str, sort_value: Any, item_id: Any) -> str:
    if hasattr(sort_value, "isoformat"):
        sort_value = sort_value.isoformat()
    raw = json.dumps(
        {"f": sort_field, "v": str(sort_value), "id": str(item_id)},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"{payload_b64}.{_sign(payload_b64)}"


def decode_cursor(cursor: str, expected_sort_field: str) -> tuple[str, str]:
    if "." not in cursor:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "invalid_cursor", "message": "Malformed cursor."}},
        )
    payload_b64, sig = cursor.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(payload_b64)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "invalid_cursor", "message": "Invalid cursor signature."}},
        )
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "invalid_cursor", "message": "Corrupted cursor payload."}},
        ) from exc
    if data.get("f") != expected_sort_field:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": {"code": "invalid_cursor", "message": "Cursor sort mismatch."}},
        )
    return str(data["v"]), str(data["id"])


def parse_sort(
    sort_param: str | None, allowed: set[str], default: str = "-created_at"
) -> tuple[str, bool]:
    spec = sort_param or default
    descending = spec.startswith("-")
    field = spec.lstrip("-")
    if field not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "invalid_sort",
                    "message": f"Sort field '{field}' is not allowed. Allowed: {', '.join(sorted(allowed))}",
                }
            },
        )
    return field, descending
