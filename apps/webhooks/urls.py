from __future__ import annotations

from django.urls import path

from apps.webhooks.views import WebhookDeleteView, WebhookListCreateView

urlpatterns = [
    path("webhooks/", WebhookListCreateView.as_view(), name="webhook-list-create"),
    path("webhooks/<uuid:endpoint_id>/", WebhookDeleteView.as_view(), name="webhook-delete"),
]
