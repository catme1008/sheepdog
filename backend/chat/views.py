"""REST API for chat sessions."""

from __future__ import annotations

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.shortcuts import get_object_or_404
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import AgentKind, AuditLog, ChatMessage, ChatSession, MessageRole
from .serializers import (
    ChatMessageSerializer,
    ChatSessionDetailSerializer,
    ChatSessionSerializer,
)
from .services import enqueue_user_message, respond_approval, stop_session_run


class SessionListCreateView(generics.ListCreateAPIView):
    serializer_class = ChatSessionSerializer

    def get_queryset(self):
        return ChatSession.objects.filter(owner=self.request.user)

    def perform_create(self, serializer):
        title = serializer.validated_data.get("title") or ""
        agent_kind = serializer.validated_data.get("agent_kind", AgentKind.CLAUDE)
        if not title:
            title = dict(AgentKind.choices).get(agent_kind, "新会话")
        serializer.save(owner=self.request.user, title=title)


class SessionDetailView(generics.RetrieveUpdateDestroyAPIView):
    def get_queryset(self):
        return ChatSession.objects.filter(owner=self.request.user)

    def get_serializer_class(self):
        if self.request.method == "GET":
            return ChatSessionDetailSerializer
        return ChatSessionSerializer


class SessionMessageCreateView(APIView):
    def post(self, request, pk):
        session = get_object_or_404(ChatSession, pk=pk, owner=request.user)
        content = (request.data.get("content") or "").strip()
        if not content:
            return Response(
                {"detail": "消息不能为空。"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        message = ChatMessage.objects.create(
            session=session,
            role=MessageRole.USER,
            content=content,
        )
        session.save(update_fields=["updated_at"])
        enqueue_user_message(session.id, message.id)
        return Response(ChatMessageSerializer(message).data, status=status.HTTP_201_CREATED)


class SessionDesktopToggleView(APIView):
    def post(self, request, pk):
        session = get_object_or_404(ChatSession, pk=pk, owner=request.user)
        enabled = bool(request.data.get("enabled"))
        session.desktop_enabled = enabled
        session.save(update_fields=["desktop_enabled", "updated_at"])
        AuditLog.objects.create(
            user=request.user,
            session=session,
            action="desktop_toggle",
            detail={"enabled": enabled},
        )
        channel_layer = get_channel_layer()
        async_to_sync(channel_layer.group_send)(
            f"session_{session.id}",
            {
                "type": "session.event",
                "event": {
                    "type": "desktop_status",
                    "enabled": enabled,
                },
            },
        )
        return Response({"desktop_enabled": enabled})


class SessionStopView(APIView):
    def post(self, request, pk):
        session = get_object_or_404(ChatSession, pk=pk, owner=request.user)
        stop_session_run(session.id)
        AuditLog.objects.create(
            user=request.user,
            session=session,
            action="stop",
            detail={},
        )
        return Response({"ok": True})


class ApprovalRespondView(APIView):
    def post(self, request, approval_id):
        approved = bool(request.data.get("approved"))
        session_id = request.data.get("session_id")
        if session_id is None:
            return Response(
                {"detail": "缺少 session_id。"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        session = get_object_or_404(
            ChatSession,
            pk=session_id,
            owner=request.user,
        )
        ok = respond_approval(session.id, approval_id, approved)
        if not ok:
            return Response(
                {"detail": "批准请求不存在或已过期。"},
                status=status.HTTP_404_NOT_FOUND,
            )
        AuditLog.objects.create(
            user=request.user,
            session=session,
            action="approval_respond",
            detail={"approval_id": approval_id, "approved": approved},
        )
        return Response({"ok": True, "approved": approved})
