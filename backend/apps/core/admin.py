from django.contrib import admin

from .models import PlatformLog, ProviderConfig


@admin.register(ProviderConfig)
class ProviderConfigAdmin(admin.ModelAdmin):
    list_display = ("kind", "name", "is_enabled", "is_default")
    list_filter = ("kind", "is_enabled")


@admin.register(PlatformLog)
class PlatformLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "level", "source", "message")
    list_filter = ("level", "source")
    search_fields = ("message",)
