from django.urls import path

from . import views

urlpatterns = [
    path("sessions/", views.SessionListCreateView.as_view(), name="session-list"),
    path(
        "sessions/<int:pk>/",
        views.SessionDetailView.as_view(),
        name="session-detail",
    ),
    path(
        "sessions/<int:pk>/messages/",
        views.SessionMessageCreateView.as_view(),
        name="session-messages",
    ),
    path(
        "sessions/<int:pk>/desktop/",
        views.SessionDesktopToggleView.as_view(),
        name="session-desktop",
    ),
    path(
        "sessions/<int:pk>/stop/",
        views.SessionStopView.as_view(),
        name="session-stop",
    ),
    path(
        "approvals/<str:approval_id>/",
        views.ApprovalRespondView.as_view(),
        name="approval-respond",
    ),
]
