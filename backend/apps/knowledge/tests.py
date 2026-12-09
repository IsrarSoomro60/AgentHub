import shutil
import socket
import tempfile
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import Membership, Organization, User
from apps.accounts.tests import PASSWORD, BaseAPITestCase, auth, register
from apps.core.models import PlatformLog

from . import crawler
from .chunking import chunk_text
from .crawler import CrawlError, FetchResult
from .extractors import parse_html
from .models import Chunk, KnowledgeBase, KnowledgeSource
from .netsafety import UnsafeURLError, check_url
from .providers import (
    EMBEDDING_DIMENSIONS,
    LocalHashEmbeddings,
    OpenAIEmbeddings,
    ProviderError,
    get_embedding_provider,
)


# --------------------------------------------------------------------------- helpers
def html(title, body, links=()):
    anchors = "".join(f'<a href="{href}">{href}</a>' for href in links)
    return f"<html><head><title>{title}</title></head><body><nav>SECRET-MENU</nav>{body}{anchors}</body></html>"


SITE = {
    "https://abc.com/robots.txt": ("text/plain", "User-agent: *\nDisallow: /private\n"),
    "https://abc.com/": (
        "text/html",
        html(
            "ABC Home",
            "<h1>Welcome to ABC</h1><p>We provide software development, AI solutions and cloud services.</p>",
            ["/about", "/private/data", "/logo.png", "https://other.com/x", "/contact#team"],
        ),
    ),
    "https://abc.com/about": (
        "text/html",
        html("About ABC", "<p>ABC was founded in 2015 and has offices in Karachi and Dubai.</p>", ["/deep"]),
    ),
    "https://abc.com/contact": ("text/html", html("Contact", "<p>Call our sales team on 021-111-222 any weekday.</p>")),
    "https://abc.com/deep": ("text/html", html("Deep", "<p>This page is two clicks away from the home page.</p>")),
    "https://abc.com/private/data": ("text/html", html("Private", "<p>Secret internal data nobody may crawl.</p>")),
}


def fake_fetch(url):
    if url in SITE:
        ctype, text = SITE[url]
        return FetchResult(url=url, content_type=ctype, text=text)
    raise CrawlError(f"{url} answered with HTTP 404.")


def make_pdf(text):
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


FAQS = [
    {"question": "Do you ship internationally?", "answer": "Yes, we ship internationally within seven days."},
    {"question": "What are your opening hours?", "answer": "We are open Monday to Friday, nine to five."},
    {"question": "How do I reset my password?", "answer": "Use the forgot password link on the login page."},
]


# --------------------------------------------------------------------------- unit tests
class ChunkingTests(SimpleTestCase):
    def test_short_text_is_one_chunk(self):
        self.assertEqual(chunk_text("Hello world.\nSecond line."), ["Hello world.\nSecond line."])

    def test_empty_text(self):
        self.assertEqual(chunk_text("  \n \n"), [])

    def test_long_text_is_split_with_overlap(self):
        text = "\n".join(f"Sentence number {i} talks about topic {i}." for i in range(120))
        chunks = chunk_text(text, max_chars=300, overlap=60)
        self.assertGreater(len(chunks), 5)
        self.assertTrue(all(len(c) <= 300 for c in chunks))
        # consecutive chunks share some text (overlap) so answers on a boundary are not lost
        shared = set(chunks[0].split()[-5:]) & set(chunks[1].split()[:15])
        self.assertTrue(shared)
        joined = " ".join(chunks)
        self.assertIn("Sentence number 0 ", joined)
        self.assertIn("Sentence number 119 ", joined)

    def test_giant_word_and_long_line_are_wrapped(self):
        chunks = chunk_text("x" * 2500 + "\n" + ("word " * 600), max_chars=500, overlap=50)
        self.assertTrue(all(len(c) <= 500 for c in chunks))


class HtmlExtractionTests(SimpleTestCase):
    def test_strips_noise_keeps_content_and_links(self):
        page = parse_html(
            '<title>T</title><script>evil()</script><nav>MENU</nav><p>Real   content</p><footer>Phone 123</footer>'
            '<a href="/x">x</a>',
            "https://a.com/",
        )
        self.assertIn("Real content", page.text)
        self.assertIn("Phone 123", page.text)
        self.assertNotIn("evil", page.text)
        self.assertNotIn("MENU", page.text)
        self.assertEqual(page.links, ["https://a.com/x"])
        self.assertEqual(page.title, "T")
        self.assertEqual(page.text.count("T\n"), 1)  # the title appears once, not twice


class EmbeddingTests(SimpleTestCase):
    def test_local_embedding_shape_and_determinism(self):
        p = LocalHashEmbeddings()
        a, b = p.embed(["cloud services"])[0], p.embed(["cloud services"])[0]
        self.assertEqual(a, b)
        self.assertEqual(len(a), EMBEDDING_DIMENSIONS)
        self.assertAlmostEqual(sum(x * x for x in a), 1.0, places=5)
        self.assertEqual(len(p.embed([""])[0]), EMBEDDING_DIMENSIONS)  # empty text must not break

    def test_similar_text_scores_higher(self):
        p = LocalHashEmbeddings()
        q, near, far = p.embed(["cloud services pricing", "We offer cloud services at fair pricing", "Our office opens at nine"])
        dot = lambda x, y: sum(i * j for i, j in zip(x, y))  # noqa: E731
        self.assertGreater(dot(q, near), dot(q, far))

    def test_openai_provider_parses_response_and_errors(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"data": [{"index": 1, "embedding": [0.2] * EMBEDDING_DIMENSIONS}, {"index": 0, "embedding": [0.1] * EMBEDDING_DIMENSIONS}]}
        with mock.patch("apps.knowledge.providers.requests.post", return_value=resp) as post:
            vectors = OpenAIEmbeddings("k", "text-embedding-3-small").embed(["a", "b"])
        self.assertEqual(vectors[0][0], 0.1)  # re-ordered by index
        self.assertEqual(post.call_args.kwargs["json"]["dimensions"], EMBEDDING_DIMENSIONS)

        bad = mock.Mock(status_code=401)
        bad.json.return_value = {"error": {"message": "Incorrect API key"}}
        with mock.patch("apps.knowledge.providers.requests.post", return_value=bad):
            with self.assertRaisesMessage(ProviderError, "Incorrect API key"):
                OpenAIEmbeddings("k", "text-embedding-3-small").embed(["a"])

    def test_provider_selection(self):
        with override_settings(EMBEDDING_PROVIDER="openai", AI_PROVIDERS={"openai": {"api_key": ""}}):
            with self.assertRaises(ProviderError):
                get_embedding_provider()
        with override_settings(EMBEDDING_PROVIDER="auto", AI_PROVIDERS={"openai": {"api_key": "sk-x"}}):
            self.assertEqual(get_embedding_provider().model_id, "openai:text-embedding-3-small")
        with override_settings(EMBEDDING_PROVIDER="auto", AI_PROVIDERS={"openai": {"api_key": ""}}):
            self.assertEqual(get_embedding_provider().model_id, "local:hash-v1")


class NetSafetyTests(SimpleTestCase):
    def test_blocks_internal_and_odd_urls(self):
        for url in (
            "http://127.0.0.1/", "http://localhost/admin", "http://10.0.0.5/", "http://192.168.1.1/",
            "http://169.254.169.254/latest/meta-data", "http://[::1]/", "http://[::ffff:127.0.0.1]/",
            "http://metadata.internal/", "ftp://example.com/", "file:///etc/passwd",
            "http://user:pw@example.com/", "http://example.com:22/", "javascript:alert(1)", "not a url",
        ):  # fmt: skip
            with self.subTest(url=url), self.assertRaises(UnsafeURLError):
                check_url(url, resolve=False)

    def test_allows_public_urls(self):
        self.assertEqual(check_url("https://example.com/page", resolve=False), "https://example.com/page")
        self.assertEqual(check_url("http://8.8.8.8/", resolve=False), "http://8.8.8.8/")

    def test_hostname_resolving_to_private_ip_is_blocked(self):
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 443))]
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with mock.patch("apps.knowledge.netsafety.socket.getaddrinfo", return_value=private):
            with self.assertRaises(UnsafeURLError):
                check_url("https://sneaky.example.com/")
        with mock.patch("apps.knowledge.netsafety.socket.getaddrinfo", return_value=public):
            check_url("https://fine.example.com/")

    def test_private_urls_allowed_only_with_dev_setting(self):
        with override_settings(KNOWLEDGE_ALLOW_PRIVATE_URLS=True):
            check_url("http://localhost:8000/")


class FetchTests(SimpleTestCase):
    def test_redirect_to_internal_address_is_blocked(self):
        redirect = mock.Mock(status_code=302, headers={"Location": "http://169.254.169.254/latest/"})
        public = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with mock.patch("apps.knowledge.netsafety.socket.getaddrinfo", return_value=public), mock.patch(
            "apps.knowledge.crawler.requests.get", return_value=redirect
        ) as get:
            with self.assertRaisesMessage(CrawlError, "not allowed"):
                crawler.fetch("https://redirector.example.com/")
        self.assertEqual(get.call_count, 1)  # the internal address was never requested


class CrawlerTests(SimpleTestCase):
    def crawl(self, **kw):
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=fake_fetch):
            return crawler.crawl("https://abc.com/", **kw)

    def test_crawls_same_site_only_and_respects_rules(self):
        pages = self.crawl(max_pages=20, max_depth=2)
        urls = {p.url for p in pages}
        self.assertEqual(urls, {"https://abc.com/", "https://abc.com/about", "https://abc.com/contact", "https://abc.com/deep"})
        text = " ".join(p.text for p in pages)
        self.assertIn("cloud services", text)
        self.assertNotIn("SECRET-MENU", text)  # navigation removed
        self.assertNotIn("Secret internal", text)  # robots.txt Disallow respected

    def test_depth_and_page_limits(self):
        self.assertEqual({p.url for p in self.crawl(max_depth=0)}, {"https://abc.com/"})
        self.assertNotIn("https://abc.com/deep", {p.url for p in self.crawl(max_depth=1)})
        self.assertEqual(len(self.crawl(max_pages=2)), 2)

    def test_start_page_failure_is_reported(self):
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=CrawlError("HTTP 500")):
            with self.assertRaisesMessage(CrawlError, "HTTP 500"):
                crawler.crawl("https://abc.com/")

    def test_robots_blocks_everything(self):
        site = {**SITE, "https://abc.com/robots.txt": ("text/plain", "User-agent: *\nDisallow: /\n")}
        fetch = lambda url: FetchResult(url, *site[url]) if url in site else (_ for _ in ()).throw(CrawlError("404"))  # noqa: E731
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=fetch):
            with self.assertRaisesMessage(CrawlError, "robots.txt"):
                crawler.crawl("https://abc.com/")


# --------------------------------------------------------------------------- API tests
class KnowledgeAPITestCase(BaseAPITestCase):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self._media_override = override_settings(MEDIA_ROOT=self.media)
        self._media_override.enable()
        self.addCleanup(self._media_override.disable)
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)

        self.a = register(self.client, "a@a.com", "Alpha").data
        self.b = register(self.client, "b@b.com", "Beta").data
        self.client.credentials()
        auth(self.client, self.a["tokens"])
        self.kb = self.make_kb()

    def make_kb(self, name="Docs"):
        r = self.client.post(reverse("knowledge-base-list"), {"name": name}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        return r.data["id"]

    def add_source(self, fmt="json", expect=201, **payload):
        payload.setdefault("knowledge_base", self.kb)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("knowledge-source-list"), payload, format=fmt)
        self.assertEqual(r.status_code, expect, r.data)
        return r

    def source(self, source_id):
        return self.client.get(reverse("knowledge-source-detail", args=[source_id])).data

    def search(self, query, kb=None, **kw):
        return self.client.post(reverse("knowledge-base-search", args=[kb or self.kb]), {"query": query, **kw}, format="json")


class SourceIndexingTests(KnowledgeAPITestCase):
    def test_faq_source_is_indexed_and_search_ranks_correctly(self):
        r = self.add_source(source_type="faq", faqs=FAQS)
        s = self.source(r.data["id"])
        self.assertEqual((s["status"], s["chunk_count"], s["error"]), ("indexed", 3, ""))
        self.assertIsNotNone(s["last_synced_at"])
        self.assertEqual(len(s["faqs"]), 3)
        top = self.search("do you ship internationally").data["results"][0]
        self.assertIn("ship internationally", top["content"])
        self.assertEqual(self.search("reset my password").data["results"][0]["content"].count("password"), 2)
        kb = self.client.get(reverse("knowledge-base-detail", args=[self.kb])).data
        self.assertEqual((kb["sources_count"], kb["chunks_count"]), (1, 3))
        self.assertEqual(Chunk.objects.first().embedding_model, "local:hash-v1")

    def test_text_and_product_sources(self):
        t = self.add_source(source_type="text", text_content="Our refund policy allows returns within thirty days.", title="Policy")
        p = self.add_source(
            source_type="product",
            items=[{"name": "Premium Support", "description": "24/7 phone help", "price": "$99"}, {"name": "Consulting"}],
        )
        self.assertEqual(self.source(t.data["id"])["status"], "indexed")
        self.assertEqual(self.source(p.data["id"])["chunk_count"], 2)
        self.assertIn("refund policy", self.search("refund policy returns").data["results"][0]["content"])
        self.assertIn("Premium Support", self.search("premium support price").data["results"][0]["content"])

    def test_pdf_upload(self):
        pdf = SimpleUploadedFile("guide.pdf", make_pdf("Our warranty lasts two years"), content_type="application/pdf")
        r = self.add_source(fmt="multipart", source_type="pdf", file=pdf)
        s = self.source(r.data["id"])
        self.assertEqual((s["status"], s["file_name"], s["title"]), ("indexed", "guide.pdf", "guide.pdf"))
        self.assertIn("warranty", self.search("warranty two years").data["results"][0]["content"])

    def test_text_document_upload(self):
        doc = SimpleUploadedFile("notes.md", b"# Notes\nDelivery takes five working days.", content_type="text/markdown")
        r = self.add_source(fmt="multipart", source_type="document", file=doc)
        self.assertEqual(self.source(r.data["id"])["status"], "indexed")
        self.assertIn("five working days", self.search("delivery working days").data["results"][0]["content"])

    def test_upload_validation(self):
        fake = SimpleUploadedFile("evil.pdf", b"<html>not a pdf</html>")
        self.assertIn("file", self.add_source(fmt="multipart", expect=400, source_type="pdf", file=fake).data)
        wrong = SimpleUploadedFile("a.exe", b"MZ")
        self.assertIn("file", self.add_source(fmt="multipart", expect=400, source_type="document", file=wrong).data)
        txt = SimpleUploadedFile("a.txt", b"hello")
        self.assertIn("file", self.add_source(fmt="multipart", expect=400, source_type="pdf", file=txt).data)
        with override_settings(KNOWLEDGE_MAX_UPLOAD_MB=0):
            big = SimpleUploadedFile("a.pdf", make_pdf("x"))
            self.assertIn("file", self.add_source(fmt="multipart", expect=400, source_type="pdf", file=big).data)
        self.assertIn("file", self.add_source(expect=400, source_type="pdf").data)  # nothing uploaded

    def test_corrupt_pdf_fails_with_readable_error(self):
        broken = SimpleUploadedFile("broken.pdf", b"%PDF-1.4 this is not really a pdf")
        s = self.source(self.add_source(fmt="multipart", source_type="pdf", file=broken).data["id"])
        self.assertEqual(s["status"], "failed")
        self.assertTrue(s["error"])

    def test_website_crawl_source(self):
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=fake_fetch):
            r = self.add_source(source_type="website_crawl", url="https://abc.com/", max_pages=10, max_depth=2)
        s = self.source(r.data["id"])
        self.assertEqual(s["status"], "indexed")
        self.assertGreaterEqual(s["chunk_count"], 4)
        hit = self.search("founded offices Karachi Dubai").data["results"][0]
        self.assertEqual(hit["source_url"], "https://abc.com/about")

    def test_single_url_source(self):
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=fake_fetch):
            r = self.add_source(source_type="url", url="https://abc.com/contact")
        self.assertEqual(self.source(r.data["id"])["status"], "indexed")
        self.assertEqual(self.search("sales team call").data["results"][0]["source_url"], "https://abc.com/contact")

    def test_crawl_failure_is_reported_not_raised(self):
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=CrawlError("Could not reach nowhere.example.com")):
            r = self.add_source(source_type="url", url="https://nowhere.example.com/")
        s = self.source(r.data["id"])
        self.assertEqual((s["status"], s["chunk_count"]), ("failed", 0))
        self.assertIn("Could not reach", s["error"])

    def test_failed_resync_keeps_old_knowledge(self):
        sid = self.add_source(source_type="faq", faqs=FAQS).data["id"]
        with mock.patch("apps.knowledge.pipeline.get_embedding_provider", side_effect=ProviderError("model offline")):
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(reverse("knowledge-source-resync", args=[sid]))
        self.assertEqual(r.status_code, 202)
        s = self.source(sid)
        self.assertEqual((s["status"], s["error"]), ("failed", "model offline"))
        self.assertEqual(Chunk.objects.filter(source_id=sid).count(), 3)  # nothing was wiped
        self.assertEqual(self.search("ship internationally").status_code, 200)
        self.assertTrue(self.search("ship internationally").data["results"])

    def test_unexpected_error_is_logged_and_hidden(self):
        with mock.patch("apps.knowledge.pipeline.collect_documents", side_effect=RuntimeError("db password=hunter2")):
            sid = self.add_source(source_type="text", text_content="Some text here").data["id"]
        s = self.source(sid)
        self.assertEqual(s["status"], "failed")
        self.assertNotIn("hunter2", s["error"])
        self.assertTrue(PlatformLog.objects.filter(level="error", source="knowledge.index_source").exists())

    def test_empty_content_fails_cleanly(self):
        sid = self.add_source(source_type="url", url="https://abc.com/").data["id"]  # no mock: but pages are empty below
        with mock.patch("apps.knowledge.crawler.fetch", return_value=FetchResult("https://abc.com/", "text/plain", "   ")):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(reverse("knowledge-source-resync", args=[sid]))
        self.assertEqual(self.source(sid)["status"], "failed")

    def test_edit_reindexes_and_replaces_old_chunks(self):
        sid = self.add_source(source_type="text", text_content="The office is in Karachi near the airport.").data["id"]
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(reverse("knowledge-source-detail", args=[sid]), {"text_content": "The office moved to Lahore."}, format="json")
        self.assertEqual(r.status_code, 200)
        contents = " ".join(Chunk.objects.filter(source_id=sid).values_list("content", flat=True))
        self.assertIn("Lahore", contents)
        self.assertNotIn("Karachi", contents)
        # a title-only change does not trigger re-indexing
        before = self.source(sid)["last_synced_at"]
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(reverse("knowledge-source-detail", args=[sid]), {"title": "Renamed"}, format="json")
        self.assertEqual(self.source(sid)["last_synced_at"], before)

    def test_delete_source_removes_chunks_and_file(self):
        pdf = SimpleUploadedFile("x.pdf", make_pdf("Delete me please"))
        sid = self.add_source(fmt="multipart", source_type="pdf", file=pdf).data["id"]
        path = KnowledgeSource.objects.get(pk=sid).file.path
        self.assertEqual(self.client.delete(reverse("knowledge-source-detail", args=[sid])).status_code, 204)
        self.assertEqual(Chunk.objects.count(), 0)
        import os

        self.assertFalse(os.path.exists(path))

    def test_resync_busy_and_knowledge_base_resync(self):
        sid = self.add_source(source_type="text", text_content="Hello there world").data["id"]
        KnowledgeSource.objects.filter(pk=sid).update(status="processing")
        self.assertEqual(self.client.post(reverse("knowledge-source-resync", args=[sid])).status_code, 409)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("knowledge-base-resync", args=[self.kb]))
        self.assertEqual(r.data, {"queued": 0})  # the only source is busy
        KnowledgeSource.objects.filter(pk=sid).update(status="indexed")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("knowledge-base-resync", args=[self.kb]))
        self.assertEqual(r.data, {"queued": 1})

    def test_queue_down_marks_source_failed_without_breaking_request(self):
        with override_settings(KNOWLEDGE_INDEX_INLINE=False), mock.patch(
            "apps.knowledge.tasks.index_source_task.delay", side_effect=ConnectionError("redis down")
        ):
            sid = self.add_source(source_type="text", text_content="Some text").data["id"]
        s = self.source(sid)
        self.assertEqual(s["status"], "failed")
        self.assertIn("queue", s["error"])

    def test_vectors_from_another_model_are_ignored(self):
        self.add_source(source_type="faq", faqs=FAQS)
        Chunk.objects.update(embedding_model="openai:text-embedding-3-small")
        self.assertEqual(self.search("ship internationally").data["results"], [])

    def test_filters(self):
        self.add_source(source_type="text", text_content="alpha text")
        self.add_source(source_type="faq", faqs=FAQS)
        url = reverse("knowledge-source-list")
        self.assertEqual(self.client.get(url, {"source_type": "faq"}).data["count"], 1)
        self.assertEqual(self.client.get(url, {"knowledge_base": self.kb, "status": "indexed"}).data["count"], 2)
        other = self.make_kb("Other")
        self.assertEqual(self.client.get(url, {"knowledge_base": other}).data["count"], 0)


class SourceValidationTests(KnowledgeAPITestCase):
    def test_validation_errors(self):
        cases = [
            ({"source_type": "website_crawl"}, "url"),
            ({"source_type": "website_crawl", "url": "http://127.0.0.1/admin"}, "url"),
            ({"source_type": "url", "url": "http://169.254.169.254/latest/meta-data"}, "url"),
            ({"source_type": "url", "url": "file:///etc/passwd"}, "url"),
            ({"source_type": "text", "text_content": "   "}, "text_content"),
            ({"source_type": "faq", "faqs": [{"question": "Only a question", "answer": ""}]}, "faqs"),
            ({"source_type": "faq"}, "faqs"),
            ({"source_type": "product", "items": [{"price": "$5"}]}, "items"),
            ({"source_type": "website_crawl", "url": "https://abc.com", "max_pages": 5000}, "max_pages"),
            ({"source_type": "nonsense"}, "source_type"),
            ({}, "source_type"),
        ]
        for payload, field in cases:
            with self.subTest(payload=payload):
                self.assertIn(field, self.add_source(expect=400, **payload).data)
        self.assertEqual(KnowledgeSource.objects.count(), 0)

    def test_type_and_knowledge_base_cannot_change(self):
        sid = self.add_source(source_type="text", text_content="Hello world text").data["id"]
        url = reverse("knowledge-source-detail", args=[sid])
        self.assertEqual(self.client.patch(url, {"source_type": "faq"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"knowledge_base": self.make_kb("Two")}, format="json").status_code, 400)

    def test_unsafe_url_is_blocked_again_at_fetch_time(self):
        # created while the host looked fine, but by the time it is fetched it resolves to an internal address
        private = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.9.9.9", 443))]
        with mock.patch("apps.knowledge.netsafety.socket.getaddrinfo", return_value=private):
            sid = self.add_source(source_type="url", url="https://rebind.example.com/").data["id"]
        s = self.source(sid)
        self.assertEqual(s["status"], "failed")
        self.assertIn("not allowed", s["error"])


class TenantAndRoleTests(KnowledgeAPITestCase):
    def setUp(self):
        super().setUp()
        self.sid = self.add_source(source_type="faq", faqs=FAQS).data["id"]
        self.org_a = Organization.objects.get(name="Alpha")

    def test_other_organization_sees_nothing(self):
        auth(self.client, self.b["tokens"])
        self.assertEqual(self.client.get(reverse("knowledge-base-list")).data["count"], 0)
        self.assertEqual(self.client.get(reverse("knowledge-source-list")).data["count"], 0)
        for name, args in (
            ("knowledge-base-detail", [self.kb]), ("knowledge-source-detail", [self.sid]),
            ("knowledge-base-search", [self.kb]), ("knowledge-base-resync", [self.kb]),
            ("knowledge-source-resync", [self.sid]),
        ):  # fmt: skip
            with self.subTest(route=name):
                r = self.client.post(reverse(name, args=args), {"query": "ship"}, format="json") if "search" in name or "resync" in name else self.client.get(reverse(name, args=args))
                self.assertEqual(r.status_code, 404)
        self.assertEqual(self.client.delete(reverse("knowledge-source-detail", args=[self.sid])).status_code, 404)
        self.assertEqual(self.client.delete(reverse("knowledge-base-detail", args=[self.kb])).status_code, 404)
        self.assertEqual(Chunk.objects.filter(source_id=self.sid).count(), 3)

    def test_cannot_attach_source_or_website_across_organizations(self):
        auth(self.client, self.b["tokens"])
        r = self.client.post(reverse("knowledge-source-list"), {"knowledge_base": self.kb, "source_type": "text", "text_content": "x y z"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("knowledge_base", r.data)
        # and a knowledge base cannot be linked to another organization's website
        auth(self.client, self.a["tokens"])
        site = self.client.post(reverse("website-list"), {"name": "S", "url": "https://s.com"}, format="json").data["id"]
        auth(self.client, self.b["tokens"])
        r = self.client.post(reverse("knowledge-base-list"), {"name": "Mine", "website": site}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_search_never_returns_other_tenants_chunks(self):
        auth(self.client, self.b["tokens"])
        kb_b = self.make_kb("B docs")
        self.add_source(knowledge_base=kb_b, source_type="text", text_content="Beta only secret formula zebra")
        hits = self.search("ship internationally", kb=kb_b).data["results"]
        self.assertTrue(all("ship" not in h["content"] for h in hits))

    def test_roles(self):
        org = self.org_a
        for email, role in (("viewer@a.com", "viewer"), ("member@a.com", "member"), ("admin@a.com", "admin")):
            Membership.objects.create(user=User.objects.create_user(email, PASSWORD), organization=org, role=role)

        def login(email):
            return self.client.post(reverse("login"), {"email": email, "password": PASSWORD}, format="json").data["tokens"]

        auth(self.client, login("viewer@a.com"))
        self.assertEqual(self.client.get(reverse("knowledge-source-list")).status_code, 200)
        self.assertEqual(self.search("ship").status_code, 200)  # viewers may test retrieval
        self.assertEqual(self.client.post(reverse("knowledge-source-list"), {"knowledge_base": self.kb, "source_type": "text", "text_content": "a b c"}, format="json").status_code, 403)

        auth(self.client, login("member@a.com"))
        self.assertEqual(self.client.delete(reverse("knowledge-source-detail", args=[self.sid])).status_code, 204)
        self.assertEqual(self.client.delete(reverse("knowledge-base-detail", args=[self.kb])).status_code, 403)

        auth(self.client, login("admin@a.com"))
        self.assertEqual(self.client.delete(reverse("knowledge-base-detail", args=[self.kb])).status_code, 204)
        self.assertEqual(KnowledgeBase.objects.filter(pk=self.kb).count(), 0)

    def test_requires_authentication(self):
        self.client.credentials()
        self.assertEqual(self.client.get(reverse("knowledge-source-list")).status_code, 401)


class WebsiteAutoKnowledgeTests(KnowledgeAPITestCase):
    PAYLOAD = {
        "name": "ABC",
        "url": "https://abc.com/",
        "company_name": "ABC Ltd",
        "description": "We build custom software.",
        "contact_phone": "021-111-222",
        "business_hours": {"mon": "09:00-17:00", "sat": "closed"},
        "faqs": [{"question": "Do you offer warranties?", "answer": "Yes, a two year warranty."}],
        "products_services": [{"name": "Cloud hosting", "price": "$20"}],
    }

    def create_website(self, **over):
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=fake_fetch), self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("website-list"), {**self.PAYLOAD, **over}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        return r.data["id"]

    def kb_of(self, website_id):
        return KnowledgeBase.objects.get(website_id=website_id)

    def test_adding_a_website_builds_knowledge_automatically(self):
        wid = self.create_website()
        kb = self.kb_of(wid)
        sources = {s.options.get("auto_crawl") and "crawl" or "profile": s for s in kb.sources.all()}
        self.assertEqual(set(sources), {"crawl", "profile"})
        self.assertEqual({s.status for s in sources.values()}, {"indexed"})
        # the crawled site and the typed-in business details are both searchable
        self.assertIn("cloud services", self.search("software development cloud services", kb=kb.pk).data["results"][0]["content"])
        hours = self.search("business hours Monday 09:00", kb=kb.pk).data["results"][0]["content"]
        self.assertIn("Monday 09:00-17:00", hours)
        self.assertIn("Saturday closed", hours)

    def test_editing_website_refreshes_only_what_changed(self):
        wid = self.create_website()
        kb = self.kb_of(wid)
        crawl = kb.sources.get(options__auto_crawl=True)
        crawl_synced = crawl.last_synced_at
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(reverse("website-detail", args=[wid]), {"contact_phone": "999-000-111"}, format="json")
        self.assertEqual(r.status_code, 200)
        profile = kb.sources.get(options__auto_profile=True)
        self.assertIn("999-000-111", " ".join(profile.chunks.values_list("content", flat=True)))
        self.assertNotIn("021-111-222", " ".join(profile.chunks.values_list("content", flat=True)))
        crawl.refresh_from_db()
        self.assertEqual(crawl.last_synced_at, crawl_synced)  # URL unchanged: no re-crawl
        self.assertEqual(kb.sources.count(), 2)  # no duplicates

    def test_changing_website_url_recrawls(self):
        wid = self.create_website()
        crawl = self.kb_of(wid).sources.get(options__auto_crawl=True)
        with mock.patch("apps.knowledge.crawler.fetch", side_effect=CrawlError("HTTP 404")), self.captureOnCommitCallbacks(execute=True):
            self.client.patch(reverse("website-detail", args=[wid]), {"url": "https://new.example.com/"}, format="json")
        crawl.refresh_from_db()
        self.assertEqual((crawl.url, crawl.status), ("https://new.example.com/", "failed"))
        self.assertGreater(crawl.chunk_count, 0)  # previous knowledge kept until a crawl succeeds

    def test_managed_sources_cannot_be_edited_directly(self):
        wid = self.create_website()
        profile = self.kb_of(wid).sources.get(options__auto_profile=True)
        r = self.client.patch(reverse("knowledge-source-detail", args=[profile.pk]), {"text_content": "hacked"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(self.client.get(reverse("knowledge-source-detail", args=[profile.pk])).data["managed"])
        # but they can be re-synced and deleted
        self.assertEqual(self.client.delete(reverse("knowledge-source-detail", args=[profile.pk])).status_code, 204)

    def test_deleting_website_keeps_its_knowledge_base(self):
        wid = self.create_website()
        kb = self.kb_of(wid)
        self.assertEqual(self.client.delete(reverse("website-detail", args=[wid])).status_code, 204)
        kb.refresh_from_db()
        self.assertIsNone(kb.website_id)


class BadIdFilterTests(KnowledgeAPITestCase):
    def test_malformed_ids_in_filters_are_a_400_not_a_crash(self):
        for route, params in (("knowledge-base-list", {"website": "abc"}), ("knowledge-source-list", {"knowledge_base": "abc"})):
            with self.subTest(route=route):
                r = self.client.get(reverse(route), params)
                self.assertEqual(r.status_code, 400)
                self.assertIn(next(iter(params)), r.data)
