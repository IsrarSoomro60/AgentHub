import logging

from celery import shared_task
from django.conf import settings
from django.db import transaction

from .models import KnowledgeSource
from .pipeline import index_source

logger = logging.getLogger(__name__)


@shared_task(name="knowledge.index_source")
def index_source_task(source_id):
    index_source(source_id)


def _dispatch(source_id):
    if settings.KNOWLEDGE_INDEX_INLINE:
        index_source(source_id)
        return
    try:
        index_source_task.delay(str(source_id))
    except Exception:  # noqa: BLE001 - e.g. Redis is down; don't fail the user's request
        logger.exception("Could not queue indexing for source %s", source_id)
        KnowledgeSource.objects.filter(pk=source_id).update(
            status=KnowledgeSource.Status.FAILED,
            error="Could not start indexing (job queue unavailable). Please try re-syncing in a moment.",
        )


def enqueue_indexing(source: KnowledgeSource) -> None:
    """Mark the source pending and index it once the surrounding transaction has committed."""
    KnowledgeSource.objects.filter(pk=source.pk).update(status=KnowledgeSource.Status.PENDING, error="")
    transaction.on_commit(lambda: _dispatch(source.pk))
