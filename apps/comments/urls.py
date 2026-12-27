from __future__ import annotations

from django.urls import path

from apps.comments.views import CommentDetailView, CommentListCreateView

urlpatterns = [
    path("comments/", CommentListCreateView.as_view(), name="comment-list-create"),
    path("comments/<uuid:comment_id>/", CommentDetailView.as_view(), name="comment-detail"),
]
