"""Signed opaque keyset cursor pagination with allow-listed sorting."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from typing import Any

from django.conf import settings
from django.db.models import Q, QuerySet


class InvalidCursorError(ValueError):
    """Raised when a pagination cursor is malformed, tampered, or mismatched."""


def _sign(payload_b64: str) -> str:
    secret = settings.CURSOR_SIGNING_SECRET.encode("utf-8")
    return hmac.new(secret, payload_b64.encode("utf-8"), hashlib.sha256).hexdigest()


def encode_cursor(sort_field: str, sort_value: Any, item_id: Any) -> str:
    raw = json.dumps(
        {"f": sort_field, "v": str(sort_value), "id": str(item_id)},
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = _sign(payload_b64)
    return f"{payload_b64}.{sig}"


def decode_cursor(cursor: str, expected_sort_field: str) -> tuple[str, str]:
    if "." not in cursor:
        raise InvalidCursorError("Malformed cursor.")
    payload_b64, sig = cursor.rsplit(".", 1)
    expected_sig = _sign(payload_b64)
    if not hmac.compare_digest(sig, expected_sig):
        raise InvalidCursorError("Invalid cursor signature.")
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
    except Exception as exc:
        raise InvalidCursorError("Corrupted cursor payload.") from exc
    if data.get("f") != expected_sort_field:
        raise InvalidCursorError("Cursor does not match requested sort field.")
    return str(data["v"]), str(data["id"])


def apply_keyset_pagination(
    queryset: QuerySet[Any],
    *,
    sort_param: str | None,
    allowed_sorts: set[str],
    default_sort: str = "-created_at",
    cursor: str | None = None,
    limit: int = 20,
    max_limit: int = 100,
) -> tuple[list[Any], str | None, bool]:
    """Apply allow-listed sorting and keyset pagination to a Django QuerySet."""
    sort_spec = sort_param or default_sort
    descending = sort_spec.startswith("-")
    field_name = sort_spec.lstrip("-")
    if field_name not in allowed_sorts:
        sort_spec = default_sort
        descending = sort_spec.startswith("-")
        field_name = sort_spec.lstrip("-")

    safe_limit = max(1, min(int(limit), max_limit))
    order_fields = [f"-{field_name}", "-id"] if descending else [field_name, "id"]
    qs = queryset.order_by(*order_fields)

    if cursor:
        last_val, last_id = decode_cursor(cursor, field_name)
        op = "lt" if descending else "gt"
        qs = qs.filter(
            Q(**{f"{field_name}__{op}": last_val})
            | (Q(**{field_name: last_val}) & Q(**{f"id__{op}": last_id}))
        )

    rows = list(qs[: safe_limit + 1])
    has_more = len(rows) > safe_limit
    page = rows[:safe_limit]
    next_cursor: str | None = None
    if has_more and page:
        last = page[-1]
        val = getattr(last, field_name)
        if hasattr(val, "isoformat"):
            val = val.isoformat()
        next_cursor = encode_cursor(field_name, val, last.id)

    return page, next_cursor, has_more
