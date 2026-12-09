"""
Data source -> content processing -> chunking -> embeddings -> vector database.

`index_source` is safe to run again at any time (re-sync): new chunks are built first and only then swap the old
ones in a single transaction, so a failed re-sync never wipes knowledge that already works.
"""
import logging
from dataclasses import dataclass, field

from django.db import transaction
from django.utils import timezone

from apps.core.models import PlatformLog

from . import crawler
from .chunking import chunk_text, estimate_tokens
from .extractors import ExtractionError, decode_text, pdf_pages
from .models import Chunk, KnowledgeSource
from .providers import ProviderError, get_embedding_provider

logger = logging.getLogger(__name__)

MAX_CHUNKS_PER_SOURCE = 2000
MAX_TEXT_CHARS = 500_000


class IndexingError(Exception):
    """Indexing failed for a reason the user can act on. The message is safe to show."""


@dataclass
class Document:
    text: str
    title: str = ""
    url: str = ""
    metadata: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- collect
def collect_documents(source: KnowledgeSource) -> list[Document]:
    kind = source.source_type
    opts = source.options or {}
    T = KnowledgeSource.SourceType

    if kind == T.WEBSITE_CRAWL:
        pages = crawler.crawl(
            source.url,
            max_pages=int(opts.get("max_pages", crawler.DEFAULT_MAX_PAGES)),
            max_depth=int(opts.get("max_depth", crawler.DEFAULT_MAX_DEPTH)),
        )
        return [Document(p.text, p.title, p.url) for p in pages]

    if kind == T.URL:
        page, _ = crawler.page_from_result(crawler.fetch(source.url))
        return [Document(page.text, page.title, page.url)]

    if kind == T.PDF:
        with source.file.open("rb") as fh:
            pages = pdf_pages(fh)
        return [
            Document(text, source.title, metadata={"page": number})
            for number, text in enumerate(pages, 1)
            if text.strip()
        ]

    if kind == T.DOCUMENT:
        with source.file.open("rb") as fh:
            return [Document(decode_text(fh.read(MAX_TEXT_CHARS * 4)), source.title)]

    if kind == T.TEXT:
        return [Document(source.text_content, source.title)]

    if kind == T.FAQ:
        return [
            Document(f"Question: {f['question']}\nAnswer: {f['answer']}", source.title, metadata={"type": "faq"})
            for f in opts.get("faqs", [])
        ]

    if kind == T.PRODUCT:
        docs = []
        for item in opts.get("items", []):
            lines = [f"Product or service: {item['name']}"]
            if item.get("description"):
                lines.append(f"Description: {item['description']}")
            if item.get("price"):
                lines.append(f"Price: {item['price']}")
            docs.append(Document("\n".join(lines), source.title, metadata={"type": "product"}))
        return docs

    raise IndexingError(f"Unsupported source type '{kind}'.")


# --------------------------------------------------------------------------- index
def index_source(source_id) -> None:
    source = KnowledgeSource.objects.select_related("knowledge_base").filter(pk=source_id).first()
    if source is None:
        return  # deleted while queued
    KnowledgeSource.objects.filter(pk=source.pk).update(status=KnowledgeSource.Status.PROCESSING, error="")

    try:
        documents = collect_documents(source)
        pieces = []
        for doc in documents:
            for text in chunk_text(doc.text[:MAX_TEXT_CHARS]):
                meta = {"title": doc.title, **doc.metadata}
                pieces.append((text, doc.url or source.url, meta))
        if not pieces:
            raise IndexingError("No readable text was found in this source.")
        if len(pieces) > MAX_CHUNKS_PER_SOURCE:
            pieces = pieces[:MAX_CHUNKS_PER_SOURCE]

        provider = get_embedding_provider()
        vectors = provider.embed([p[0] for p in pieces])

        chunks = [
            Chunk(
                organization_id=source.organization_id,
                knowledge_base_id=source.knowledge_base_id,
                source=source,
                position=i,
                content=text,
                token_count=estimate_tokens(text),
                source_url=url[:200],
                metadata=meta,
                embedding=vector,
                embedding_model=provider.model_id,
            )
            for i, ((text, url, meta), vector) in enumerate(zip(pieces, vectors))
        ]
        with transaction.atomic():
            Chunk.objects.filter(source=source).delete()
            Chunk.objects.bulk_create(chunks, batch_size=200)
            KnowledgeSource.objects.filter(pk=source.pk).update(
                status=KnowledgeSource.Status.INDEXED,
                error="",
                chunk_count=len(chunks),
                last_synced_at=timezone.now(),
            )
    except (IndexingError, crawler.CrawlError, ExtractionError, ProviderError) as exc:
        _fail(source, str(exc))
    except Exception:  # noqa: BLE001 - never leave a source stuck in "processing"
        logger.exception("Unexpected error indexing source %s", source_id)
        PlatformLog.objects.create(
            level=PlatformLog.Level.ERROR,
            source="knowledge.index_source",
            message=f"Unexpected error indexing source {source_id}",
            context={"source_id": str(source_id)},
            organization_id=source.organization_id,
        )
        _fail(source, "Something went wrong while indexing. Please try re-syncing.")


def _fail(source, message):
    # a failed re-sync keeps the previously indexed chunks, so the agent keeps working with the old knowledge
    KnowledgeSource.objects.filter(pk=source.pk).update(status=KnowledgeSource.Status.FAILED, error=message[:1000])
