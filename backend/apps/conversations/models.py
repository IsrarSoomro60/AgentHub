from django.db import models

from apps.core.models import TenantModel


class Conversation(TenantModel):
    class Channel(models.TextChoices):
        WIDGET = "widget", "Website widget"
        PLAYGROUND = "playground", "Playground test"
        VOICE = "voice", "Voice call"
        API = "api", "API"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ENDED = "ended", "Ended"
        HANDED_OFF = "handed_off", "Handed off"

    agent = models.ForeignKey("agents.Agent", on_delete=models.CASCADE, related_name="conversations")
    channel = models.CharField(max_length=12, choices=Channel.choices, default=Channel.WIDGET)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)

    visitor_id = models.CharField(max_length=64, db_index=True, blank=True)
    visitor_name = models.CharField(max_length=160, blank=True)
    visitor_email = models.EmailField(blank=True)
    page_url = models.URLField(max_length=500, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    started_at = models.DateTimeField(auto_now_add=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    outcome = models.CharField(max_length=64, blank=True, help_text="resolved, lead_captured, handoff, abandoned ...")

    handoff_requested = models.BooleanField(default=False)
    handoff_reason = models.CharField(max_length=255, blank=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True)
    rating_comment = models.TextField(blank=True)
    summary = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["organization", "agent", "started_at"]),
            models.Index(fields=["organization", "status"]),
        ]


class Message(TenantModel):
    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"
        SYSTEM = "system", "System"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=10, choices=Role.choices)
    content = models.TextField()
    audio_url = models.URLField(blank=True)

    # Usage / diagnostics (shown in the playground)
    latency_ms = models.PositiveIntegerField(null=True, blank=True)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    model = models.CharField(max_length=100, blank=True)
    sources = models.JSONField(default=list, blank=True, help_text="Retrieved chunk ids used for this answer")
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["conversation", "created_at"])]


class Lead(TenantModel):
    agent = models.ForeignKey("agents.Agent", on_delete=models.CASCADE, related_name="leads")
    conversation = models.ForeignKey(
        Conversation, null=True, blank=True, on_delete=models.SET_NULL, related_name="leads"
    )
    name = models.CharField(max_length=160, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    company = models.CharField(max_length=160, blank=True)
    requirements = models.TextField(blank=True)
    source = models.CharField(max_length=64, default="chatbot", help_text="chatbot, voice, playground, api ...")
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "created_at"])]


class AgentLog(TenantModel):
    """Per-agent diagnostic log shown in the playground / dashboard."""

    class Level(models.TextChoices):
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"

    agent = models.ForeignKey("agents.Agent", on_delete=models.CASCADE, related_name="logs")
    conversation = models.ForeignKey(Conversation, null=True, blank=True, on_delete=models.SET_NULL, related_name="logs")
    level = models.CharField(max_length=8, choices=Level.choices, default=Level.INFO)
    event = models.CharField(max_length=64)
    detail = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
