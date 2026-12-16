"""Chat sessions and messages."""

from __future__ import annotations

from django.conf import settings
from django.db import models


class AgentKind(models.TextChoices):
    CODEX = "codex", "Codex"
    CLAUDE = "claude", "Claude Code"
    ANTIGRAVITY = "antigravity", "Antigravity"
    DESKTOP = "desktop", "桌面任务"


class MessageRole(models.TextChoices):
    USER = "user", "用户"
    ASSISTANT = "assistant", "助手"
    SYSTEM = "system", "系统"
    TOOL = "tool", "工具"


class ChatSession(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="chat_sessions",
    )
    title = models.CharField(max_length=200, blank=True, default="")
    agent_kind = models.CharField(
        max_length=32,
        choices=AgentKind.choices,
        default=AgentKind.CLAUDE,
    )
    external_session_id = models.CharField(max_length=255, blank=True, default="")
    working_directory = models.CharField(max_length=1024, blank=True, default="")
    desktop_enabled = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return f"{self.agent_kind}:{self.id}:{self.title or 'untitled'}"


class ChatMessage(models.Model):
    session = models.ForeignKey(
        ChatSession,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    role = models.CharField(max_length=16, choices=MessageRole.choices)
    content = models.TextField(blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"{self.role}:{self.id}"


class AuditLog(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    session = models.ForeignKey(
        ChatSession,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=64)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
