"""Retrieval: find the chunks most similar to a question. Used by the search API now and by chat agents later."""
from dataclasses import dataclass

from pgvector.django import CosineDistance

from .models import Chunk
from .providers import get_embedding_provider


@dataclass
class SearchHit:
    chunk: Chunk
    score: float  # 1.0 = identical direction, 0 = unrelated


def search(organization, knowledge_base_ids, query: str, top_k: int = 5, min_score: float = 0.0) -> list[SearchHit]:
    """Tenant-safe: always filtered by organization, and only compares vectors made by the current model."""
    query = query.strip()
    if not query or not knowledge_base_ids:
        return []
    provider = get_embedding_provider()
    vector = provider.embed([query])[0]
    rows = (
        Chunk.objects.filter(
            organization=organization,
            knowledge_base_id__in=knowledge_base_ids,
            embedding_model=provider.model_id,
            embedding__isnull=False,
        )
        .select_related("source")
        .annotate(distance=CosineDistance("embedding", vector))
        .order_by("distance")[:top_k]
    )
    hits = [SearchHit(chunk=row, score=round(1 - float(row.distance), 4)) for row in rows]
    return [h for h in hits if h.score >= min_score]
