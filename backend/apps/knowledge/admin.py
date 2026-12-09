from django.contrib import admin

from .models import Chunk, KnowledgeBase, KnowledgeSource


@admin.register(KnowledgeBase)
class KnowledgeBaseAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "website", "created_at")


@admin.register(KnowledgeSource)
class KnowledgeSourceAdmin(admin.ModelAdmin):
    list_display = ("__str__", "source_type", "status", "chunk_count", "last_synced_at")
    list_filter = ("source_type", "status")


@admin.register(Chunk)
class ChunkAdmin(admin.ModelAdmin):
    list_display = ("source", "position", "token_count")
    exclude = ("embedding",)
