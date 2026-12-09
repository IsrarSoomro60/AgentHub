import uuid

from django.db import models


class TimeStampedModel(models.Model):
    """Base for every model: UUID primary key + created/updated timestamps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class TenantQuerySet(models.QuerySet):
    def for_organization(self, organization):
        return self.filter(organization=organization)


class TenantModel(TimeStampedModel):
    """
    Base for every tenant-owned table.

    All rows carry an `organization` FK. Views must always scope queries with
    `Model.objects.for_organization(request.organization)` (enforced by the
    tenant mixin/permissions added in Phase 2).
    """

    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="%(app_label)s_%(class)s_set",
    )

    objects = TenantQuerySet.as_manager()

    class Meta:
        abstract = True


class ProviderConfig(TimeStampedModel):
    """
    Platform-level AI provider registry (managed from the admin panel).

    Lets LLM / STT / TTS providers be swapped without code changes to the rest
    of the application. Credentials are read from env/secret storage; `config`
    only holds non-secret options (default model, base URL, region, ...).
    """

    class Kind(models.TextChoices):
        LLM = "llm", "LLM"
        STT = "stt", "Speech-to-Text"
        TTS = "tts", "Text-to-Speech"
        EMBEDDING = "embedding", "Embedding"

    kind = models.CharField(max_length=16, choices=Kind.choices)
    name = models.CharField(max_length=64, help_text="e.g. openai, anthropic, deepgram")
    display_name = models.CharField(max_length=128, blank=True)
    config = models.JSONField(default=dict, blank=True)
    is_enabled = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)

    class Meta:
        unique_together = ("kind", "name")
        ordering = ["kind", "name"]

    def __str__(self):
        return f"{self.kind}:{self.name}"


class PlatformLog(TimeStampedModel):
    """Platform-wide logs/errors surfaced in the admin panel."""

    class Level(models.TextChoices):
        DEBUG = "debug", "Debug"
        INFO = "info", "Info"
        WARNING = "warning", "Warning"
        ERROR = "error", "Error"

    level = models.CharField(max_length=10, choices=Level.choices, default=Level.INFO)
    source = models.CharField(max_length=64, blank=True)
    message = models.TextField()
    context = models.JSONField(default=dict, blank=True)
    organization = models.ForeignKey(
        "accounts.Organization", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-created_at"]
