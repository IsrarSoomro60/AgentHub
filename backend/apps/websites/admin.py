from django.contrib import admin

from .models import Website


@admin.register(Website)
class WebsiteAdmin(admin.ModelAdmin):
    list_display = ("name", "url", "organization", "industry", "created_at")
    list_filter = ("industry",)
    search_fields = ("name", "url", "company_name")
