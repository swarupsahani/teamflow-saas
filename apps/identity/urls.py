from __future__ import annotations

from django.urls import path

from apps.identity.views import (
    JWKSView,
    LoginView,
    LogoutView,
    OAuthClientListCreateView,
    RefreshView,
)

urlpatterns = [
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshView.as_view(), name="auth-refresh"),
    path("auth/logout/", LogoutView.as_view(), name="auth-logout"),
    path("auth/jwks/", JWKSView.as_view(), name="auth-jwks"),
    path("integrations/clients/", OAuthClientListCreateView.as_view(), name="oauth-clients"),
]
