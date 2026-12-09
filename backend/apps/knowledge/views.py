from datetime import timedelta

from django.db.models import Count, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import filters, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Membership
from apps.core.filters import uuid_param
from apps.core.tenancy import TenantModelViewSet

from . import retrieval
from .models import KnowledgeBase, KnowledgeSource
from .providers import ProviderError
from .serializers import KnowledgeBaseSerializer, KnowledgeSourceSerializer, SearchRequestSerializer
from .tasks import enqueue_indexing

STALE_AFTER = timedelta(minutes=15)  # a "processing" source older than this is considered stuck and can be restarted


def _is_busy(source):
    return source.status == KnowledgeSource.Status.PROCESSING and source.updated_at > timezone.now() - STALE_AFTER


class KnowledgeBaseViewSet(TenantModelViewSet):
    """
    Knowledge bases of the active organization.

    Extra routes: `POST {id}/search/` (test retrieval), `POST {id}/resync/` (re-index every source).
    Deleting a knowledge base removes all its sources and chunks, so it needs admin or owner.
    """

    queryset = KnowledgeBase.objects.all()
    serializer_class = KnowledgeBaseSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "description"]
    ordering = ["-created_at"]

    @property
    def required_role(self):
        if self.action == "destroy":
            return Membership.Role.ADMIN
        if self.action == "search":
            return Membership.Role.VIEWER
        return None

    def get_queryset(self):
        qs = (
            super()
            .get_queryset()
            .annotate(sources_count=Count("sources"), chunks_count=Coalesce(Sum("sources__chunk_count"), 0))
        )
        website = uuid_param(self.request, "website")
        return qs.filter(website_id=website) if website else qs

    @action(detail=True, methods=["post"])
    def search(self, request, pk=None):
        kb = self.get_object()
        ser = SearchRequestSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            hits = retrieval.search(request.organization, [kb.pk], ser.validated_data["query"], ser.validated_data["top_k"])
        except ProviderError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response(
            {
                "query": ser.validated_data["query"],
                "results": [
                    {
                        "chunk_id": h.chunk.pk,
                        "score": h.score,
                        "content": h.chunk.content,
                        "source_id": h.chunk.source_id,
                        "source_title": h.chunk.source.title,
                        "source_url": h.chunk.source_url,
                    }
                    for h in hits
                ],
            }
        )

    @action(detail=True, methods=["post"])
    def resync(self, request, pk=None):
        kb = self.get_object()
        queued = 0
        for source in kb.sources.all():
            if not _is_busy(source):
                enqueue_indexing(source)
                queued += 1
        return Response({"queued": queued}, status=status.HTTP_202_ACCEPTED)


class KnowledgeSourceViewSet(TenantModelViewSet):
    """
    Knowledge sources (website crawl, URL, PDF, document, text, FAQ, product list).

    Indexing runs in the background: watch `status` (pending, processing, indexed, failed), `error` and `chunk_count`.
    Filters: `knowledge_base`, `source_type`, `status`, `search`.
    """

    queryset = KnowledgeSource.objects.select_related("knowledge_base")
    serializer_class = KnowledgeSourceSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["title", "url"]
    ordering = ["-created_at"]

    def get_queryset(self):
        qs = super().get_queryset()
        knowledge_base = uuid_param(self.request, "knowledge_base")
        if knowledge_base:
            qs = qs.filter(knowledge_base_id=knowledge_base)
        for param in ("source_type", "status"):
            value = self.request.query_params.get(param)
            if value:
                qs = qs.filter(**{param: value})
        return qs

    def perform_create(self, serializer):
        source = serializer.save(organization=self.request.organization)
        enqueue_indexing(source)
        source.refresh_from_db()

    def perform_update(self, serializer):
        before_opts, old_file = serializer.instance.options, serializer.instance.file.name
        source = serializer.save()
        if old_file and source.file.name != old_file:
            source.file.storage.delete(old_file)
        content_keys = {"url", "text_content", "file"}
        if content_keys & set(serializer.validated_data) or source.options != before_opts:
            enqueue_indexing(source)
            source.refresh_from_db()

    def perform_destroy(self, instance):
        if instance.file:
            instance.file.delete(save=False)
        instance.delete()  # chunks are removed by the database cascade

    @action(detail=True, methods=["post"])
    def resync(self, request, pk=None):
        """Fetch / read the source again and rebuild its chunks."""
        source = self.get_object()
        if _is_busy(source):
            return Response({"detail": "This source is already being processed."}, status=status.HTTP_409_CONFLICT)
        enqueue_indexing(source)
        source.refresh_from_db()
        return Response(self.get_serializer(source).data, status=status.HTTP_202_ACCEPTED)
