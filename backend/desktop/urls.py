from django.urls import path

from . import views

urlpatterns = [
    path("permissions/", views.PermissionsView.as_view(), name="desktop-permissions"),
    path(
        "permissions/prompt/",
        views.PermissionsPromptView.as_view(),
        name="desktop-permissions-prompt",
    ),
    path("pause/", views.DesktopPauseView.as_view(), name="desktop-pause"),
]
