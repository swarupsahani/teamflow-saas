"""Root URL configuration for TeamFlow SaaS Django/DRF service."""

from __future__ import annotations

from django.contrib import admin
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest


def health_live(request: HttpRequest) -> JsonResponse:
    return JsonResponse({"status": "ok", "service": "teamflow-web"})


def health_ready(request: HttpRequest) -> JsonResponse:
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    return JsonResponse({"status": "ready", "service": "teamflow-web"})


def metrics_view(request: HttpRequest) -> HttpResponse:
    return HttpResponse(generate_latest(), content_type=CONTENT_TYPE_LATEST)


urlpatterns = [
    path("admin/", admin.site.urls),
    path("health/live/", health_live, name="health-live"),
    path("health/ready/", health_ready, name="health-ready"),
    path("metrics/", metrics_view, name="prometheus-metrics"),
    # OpenAPI schema for Django/DRF
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    # Identity, Auth, JWKS, OAuth2 Client Management
    path("api/", include("apps.identity.urls")),
    # Tenancy, Invitations, Members, Roles, Dashboard
    path("api/", include("apps.tenancy.urls")),
    # Core Domain (Private DRF access for workspace UI)
    path("api/", include("apps.projects.urls")),
    path("api/", include("apps.tasks.urls")),
    path("api/", include("apps.comments.urls")),
    # Billing, Notifications, Audit Logs, Webhooks
    path("api/", include("apps.billing.urls")),
    path("api/", include("apps.notifications.urls")),
    path("api/", include("apps.audit.urls")),
    path("api/", include("apps.webhooks.urls")),
]
