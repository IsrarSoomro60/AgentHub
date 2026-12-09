from django.db import models

from apps.core.models import TenantModel


class Website(TenantModel):
    """A website / business owned by an organization."""

    name = models.CharField(max_length=160)
    url = models.URLField()
    company_name = models.CharField(max_length=160, blank=True)
    industry = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)

    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    business_hours = models.JSONField(default=dict, blank=True, help_text='{"mon": "09:00-17:00", ...}')
    timezone = models.CharField(max_length=64, default="UTC")

    products_services = models.JSONField(default=list, blank=True)
    faqs = models.JSONField(default=list, blank=True, help_text='[{"question": "", "answer": ""}]')
    social_links = models.JSONField(default=dict, blank=True)
    custom_instructions = models.TextField(blank=True)
    allowed_domains = models.JSONField(
        default=list, blank=True, help_text="Domains allowed to embed the widget (empty = any)"
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "created_at"])]

    def __str__(self):
        return self.name
