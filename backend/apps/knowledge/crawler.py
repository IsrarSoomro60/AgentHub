"""A polite, size-limited, same-site crawler built on top of the SSRF-safe `fetch`."""
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from django.conf import settings

from .extractors import ParsedPage, decode_text, parse_html
from .netsafety import UnsafeURLError, check_url

logger = logging.getLogger(__name__)

USER_AGENT = "AIPlatformBot/1.0 (knowledge indexer)"
MAX_BYTES = 2 * 1024 * 1024  # per page
MAX_REDIRECTS = 5
HTML_TYPES = {"text/html", "application/xhtml+xml"}
TEXT_TYPES = HTML_TYPES | {"text/plain"}
SKIP_EXTENSIONS = re.compile(
    r"\.(jpe?g|png|gif|svg|webp|ico|bmp|pdf|zip|gz|rar|7z|tar|mp3|mp4|avi|mov|wmv|webm|css|js|json|xml|woff2?|ttf|eot|exe|dmg|apk)$",
    re.I,
)

DEFAULT_MAX_PAGES = 20
DEFAULT_MAX_DEPTH = 2
MAX_PAGES_CAP = 100
MAX_DEPTH_CAP = 3
MIN_PAGE_CHARS = 30


class CrawlError(Exception):
    """Crawling failed. The message is safe to show to users."""


@dataclass
class FetchResult:
    url: str
    content_type: str
    text: str


@dataclass
class Page:
    url: str
    title: str
    text: str


def fetch(url: str) -> FetchResult:
    """GET a URL with SSRF checks on every redirect hop, a timeout and a size cap."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        try:
            check_url(current)
        except UnsafeURLError as exc:
            raise CrawlError(str(exc))
        try:
            resp = requests.get(
                current, headers={"User-Agent": USER_AGENT}, timeout=(5, 15), allow_redirects=False, stream=True
            )
        except requests.RequestException as exc:
            raise CrawlError(f"Could not reach {urlparse(current).hostname} ({type(exc).__name__}).")
        try:
            if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                current = urljoin(current, resp.headers["Location"])
                continue
            if resp.status_code != 200:
                raise CrawlError(f"{current} answered with HTTP {resp.status_code}.")
            ctype = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if ctype not in TEXT_TYPES:
                raise CrawlError(f"Unsupported content type '{ctype or 'unknown'}'.")
            body = bytearray()
            for part in resp.iter_content(64 * 1024):
                body.extend(part)
                if len(body) >= MAX_BYTES:
                    break  # keep what we have; very large pages are truncated
            return FetchResult(url=current, content_type=ctype, text=decode_text(bytes(body)))
        finally:
            resp.close()
    raise CrawlError("Too many redirects.")


def _site_key(url):
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _normalize(url):
    url, _ = urldefrag(url.strip())
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    if SKIP_EXTENSIONS.search(parsed.path):
        return None
    path = parsed.path or "/"
    netloc = parsed.hostname.lower() + (f":{parsed.port}" if parsed.port not in (None, 80, 443) else "")
    return f"{parsed.scheme}://{netloc}{path}" + (f"?{parsed.query}" if parsed.query else "")


def _load_robots(start_url):
    parts = urlparse(start_url)
    robots = RobotFileParser()
    try:
        result = fetch(f"{parts.scheme}://{parts.netloc}/robots.txt")
        robots.parse(result.text.splitlines())
    except CrawlError:
        robots.parse([])  # no robots.txt (or unreachable): everything allowed
    return robots


def page_from_result(result: FetchResult) -> tuple[Page, ParsedPage]:
    if result.content_type in HTML_TYPES:
        parsed = parse_html(result.text, result.url)
    else:
        parsed = ParsedPage(title="", text=result.text.strip(), links=[])
    return Page(url=result.url, title=parsed.title, text=parsed.text), parsed


def crawl(start_url: str, max_pages: int = DEFAULT_MAX_PAGES, max_depth: int = DEFAULT_MAX_DEPTH) -> list[Page]:
    max_pages = max(1, min(max_pages, MAX_PAGES_CAP))
    max_depth = max(0, min(max_depth, MAX_DEPTH_CAP))
    start = _normalize(start_url)
    if not start:
        raise CrawlError("This is not a valid website address.")
    site = _site_key(start)
    robots = _load_robots(start)
    if not robots.can_fetch(USER_AGENT, start):
        raise CrawlError("This website's robots.txt does not allow crawling.")

    queue, seen, pages, texts = deque([(start, 0)]), {start}, [], set()
    first = True
    while queue and len(pages) < max_pages:
        url, depth = queue.popleft()
        if not first and settings.KNOWLEDGE_CRAWL_DELAY:
            time.sleep(settings.KNOWLEDGE_CRAWL_DELAY)
        try:
            result = fetch(url)
        except CrawlError as exc:
            if first:
                raise  # the start page must work, otherwise tell the user why
            logger.info("crawl skip %s: %s", url, exc)
            continue
        finally:
            first = False

        page, parsed = page_from_result(result)
        if len(page.text) >= MIN_PAGE_CHARS and hash(page.text) not in texts:
            texts.add(hash(page.text))
            pages.append(page)

        if depth < max_depth:
            for link in parsed.links:
                nxt = _normalize(link)
                if nxt and nxt not in seen and _site_key(nxt) == site and robots.can_fetch(USER_AGENT, nxt):
                    seen.add(nxt)
                    queue.append((nxt, depth + 1))

    if not pages:
        raise CrawlError("No readable text was found on this website.")
    return pages
