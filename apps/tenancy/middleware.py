"""Tenant context cleanup middleware ensuring no cross-request context leakage."""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

from apps.tenancy.rls import set_current_tenant_id


class TenantContextMiddleware:
    """Resets thread/async-local tenant_id context at start and end of every HTTP request."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        set_current_tenant_id(None)
        try:
            return self.get_response(request)
        finally:
            set_current_tenant_id(None)
