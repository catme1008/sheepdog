"""Desktop permission and control HTTP APIs."""

from __future__ import annotations

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from chat.models import AuditLog
from desktop import controller as desktop_controller
from desktop.permissions import get_permission_status, prompt_permission


class PermissionsView(APIView):
    def get(self, request):
        return Response(get_permission_status())


class PermissionsPromptView(APIView):
    def post(self, request):
        kind = request.data.get("kind") or request.data.get("permission") or ""
        result = prompt_permission(str(kind))
        AuditLog.objects.create(
            user=request.user,
            action="permission_prompt",
            detail={"kind": kind, "result": result},
        )
        status_code = status.HTTP_200_OK if result.get("ok") else status.HTTP_400_BAD_REQUEST
        return Response(result, status=status_code)


class DesktopPauseView(APIView):
    def get(self, request):
        return Response(
            {
                "paused": desktop_controller.get_pause_state(),
                "enabled": desktop_controller.is_desktop_enabled(),
            }
        )

    def post(self, request):
        paused = bool(request.data.get("paused"))
        desktop_controller.set_paused(paused)
        if not paused:
            desktop_controller.set_desktop_enabled(True)
        AuditLog.objects.create(
            user=request.user,
            action="desktop_pause",
            detail={"paused": paused},
        )
        return Response(
            {
                "paused": desktop_controller.get_pause_state(),
                "enabled": desktop_controller.is_desktop_enabled(),
            }
        )
