"""Consistent RFC-style JSON exception handling for DRF."""

from __future__ import annotations

from typing import Any

from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from apps.tenancy.pagination import InvalidCursorError


class DomainError(APIException):
    """Base domain exception surfaced from service layer."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    default_code = "domain_error"
    default_detail = "The request could not be completed."


class ConflictError(DomainError):
    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"
    default_detail = "Resource conflict."


class ResourceNotFoundError(DomainError):
    status_code = status.HTTP_404_NOT_FOUND
    default_code = "not_found"
    default_detail = "Resource not found."


class ForbiddenError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"
    default_detail = "You do not have permission to perform this action."


def teamflow_exception_handler(exc: Exception, context: dict[str, Any]) -> Response | None:
    if isinstance(exc, InvalidCursorError):
        return Response(
            {"error": {"code": "invalid_cursor", "message": str(exc)}},
            status=status.HTTP_400_BAD_REQUEST,
        )

    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None:
        return None

    code = getattr(exc, "default_code", "error")
    detail = response.data
    if isinstance(detail, dict) and "detail" in detail:
        message = str(detail["detail"])
        errors = None
    else:
        message = "Validation or request error."
        errors = detail

    payload: dict[str, Any] = {"error": {"code": str(code), "message": message}}
    if errors is not None:
        payload["error"]["details"] = errors

    response.data = payload
    return response
