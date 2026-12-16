from django.contrib import admin

from .models import AuditLog, ChatMessage, ChatSession


class ChatMessageInline(admin.TabularInline):
    model = ChatMessage
    extra = 0
    readonly_fields = ("role", "content", "metadata", "created_at")


@admin.register(ChatSession)
class ChatSessionAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "title",
        "agent_kind",
        "owner",
        "desktop_enabled",
        "updated_at",
    )
    list_filter = ("agent_kind", "desktop_enabled")
    search_fields = ("title", "external_session_id", "owner__username")
    inlines = [ChatMessageInline]


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("id", "action", "user", "session", "created_at")
    list_filter = ("action",)
    readonly_fields = ("user", "session", "action", "detail", "created_at")
