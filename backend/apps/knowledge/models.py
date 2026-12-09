from django.db import models
from pgvector.django import HnswIndex, VectorField

from apps.core.models import TenantModel

# Embedding dimension (OpenAI text-embedding-3-small = 1536). Keep in sync with the
# embedding provider; changing it later requires a migration + re-indexing.
EMBEDDING_DIMENSIONS = 1536


class KnowledgeBase(TenantModel):
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True)
    website = models.ForeignKey(
        "websites.Website", null=True, blank=True, on_delete=models.SET_NULL, related_name="knowledge_bases"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class KnowledgeSource(TenantModel):
    class SourceType(models.TextChoices):
        WEBSITE_CRAWL = "website_crawl", "Website crawl"
        URL = "url", "Single URL"
        PDF = "pdf", "PDF"
        DOCUMENT = "document", "Document"
        TEXT = "text", "Text"
        FAQ = "faq", "FAQ"
        PRODUCT = "product", "Product / service"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        INDEXED = "indexed", "Indexed"
        FAILED = "failed", "Failed"

    knowledge_base = models.ForeignKey(KnowledgeBase, on_delete=models.CASCADE, related_name="sources")
    source_type = models.CharField(max_length=20, choices=SourceType.choices)
    title = models.CharField(max_length=255, blank=True)
    url = models.URLField(blank=True)
    file = models.FileField(upload_to="knowledge/%Y/%m/", blank=True)
    text_content = models.TextField(blank=True)
    options = models.JSONField(default=dict, blank=True, help_text="e.g. crawl depth, max pages")

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    error = models.TextField(blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    last_synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["organization", "status"])]

    def __str__(self):
        return self.title or self.url or f"{self.source_type}:{self.id}"


class Chunk(TenantModel):
    """A piece of processed content with its embedding (pgvector)."""

    knowledge_base = models.ForeignKey(KnowledgeBase, on_delete=models.CASCADE, related_name="chunks")
    source = models.ForeignKey(KnowledgeSource, on_delete=models.CASCADE, related_name="chunks")
    position = models.PositiveIntegerField(default=0)
    content = models.TextField()
    token_count = models.PositiveIntegerField(default=0)
    source_url = models.URLField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    embedding = VectorField(dimensions=EMBEDDING_DIMENSIONS, null=True, blank=True)
    # which model produced the vector; retrieval only compares vectors made by the same model
    embedding_model = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["source", "position"]
        indexes = [
            models.Index(fields=["organization", "knowledge_base"]),
            HnswIndex(
                name="chunk_embedding_hnsw",
                fields=["embedding"],
                m=16,
                ef_construction=64,
                opclasses=["vector_cosine_ops"],
            ),
        ]
