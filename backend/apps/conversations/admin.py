from django.contrib import admin

from .models import AgentLog, Conversation, Lead, Message


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("role", "content", "latency_ms", "prompt_tokens", "completion_tokens", "error")


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "agent", "channel", "status", "started_at", "duration_seconds", "rating")
    list_filter = ("channel", "status", "handoff_requested")
    inlines = [MessageInline]


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "phone", "company", "agent", "created_at")
    search_fields = ("name", "email", "company")


@admin.register(AgentLog)
class AgentLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "agent", "level", "event")
    list_filter = ("level",)
