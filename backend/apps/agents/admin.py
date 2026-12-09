from django.contrib import admin

from .models import Agent


@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = ("name", "agent_type", "status", "website", "organization", "created_at")
    list_filter = ("agent_type", "status")
    search_fields = ("name",)
