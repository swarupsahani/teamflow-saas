from __future__ import annotations

from django.urls import path

from apps.billing.views import BillingDetailView

urlpatterns = [
    path("billing/", BillingDetailView.as_view(), name="billing-detail"),
]
