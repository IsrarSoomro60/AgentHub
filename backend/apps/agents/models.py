import secrets

from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.core.models import TenantModel


def generate_public_key() -> str:
    """The public name of an agent in the embed snippet. Not secret (it is visible on the website), but unguessable."""
    return "agt_" + secrets.token_urlsafe(18)


class Agent(TenantModel):
    class AgentType(models.TextChoices):
        CHATBOT = "chatbot", "AI Chatbot"
        VOICE = "voice", "AI Voice Agent"
        CONVERSATIONAL = "conversational", "Conversational AI Agent"
        # Future channels: whatsapp, facebook, instagram ...

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        TESTING = "testing", "Testing"
        PUBLISHED = "published", "Published"
        PAUSED = "paused", "Paused"
        ARCHIVED = "archived", "Archived"

    website = models.ForeignKey("websites.Website", on_delete=models.CASCADE, related_name="agents")
    knowledge_bases = models.ManyToManyField("knowledge.KnowledgeBase", blank=True, related_name="agents")

    public_key = models.CharField(max_length=40, unique=True, default=generate_public_key, editable=False)
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    agent_type = models.CharField(max_length=20, choices=AgentType.choices, default=AgentType.CHATBOT)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True)

    # --- AI configuration (provider-agnostic) ---
    llm_provider = models.CharField(max_length=64, default="demo")
    model = models.CharField(max_length=100, default="demo")
    temperature = models.FloatField(default=0.3)
    max_tokens = models.PositiveIntegerField(default=600, help_text="Longest answer the model may write")
    system_instructions = models.TextField(blank=True)
    personality = models.TextField(blank=True)
    tone = models.CharField(max_length=64, blank=True)
    language = models.CharField(max_length=16, default="en")
    welcome_message = models.TextField(blank=True)
    conversation_rules = models.TextField(blank=True)
    business_information = models.TextField(blank=True)
    faqs = models.JSONField(default=list, blank=True)
    restricted_topics = models.JSONField(default=list, blank=True)
    escalation_rules = models.JSONField(default=list, blank=True)

    # --- Human handoff: {"method": "email|phone|form|live_agent|crm", "target": "...", "triggers": [...]}
    handoff_config = models.JSONField(default=dict, blank=True)
    # --- Lead capture: {"enabled": true, "fields": ["name","email","phone"], "prompt": "..."}
    lead_config = models.JSONField(default=dict, blank=True)

    # --- Chat widget customisation: name, avatar, theme, position, size, suggested questions, branding
    widget_config = models.JSONField(default=dict, blank=True)

    # --- Voice: stt/tts provider, voice, accent, speed, greeting, call behaviour, business hours, fallback
    voice_config = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "status"])]
        constraints = [
            # two live agents of one website cannot share a name (case-insensitive); archived agents free their name
            models.UniqueConstraint(
                Lower("name"),
                "website",
                condition=~Q(status="archived"),
                name="agent_unique_active_name_per_website",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.agent_type})"
