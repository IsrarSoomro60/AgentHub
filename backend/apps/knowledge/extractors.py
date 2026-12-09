"""Turn raw HTML / PDF / text into clean text."""
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pypdf import PdfReader
from pypdf.errors import PyPdfError

STRIP_TAGS = ["head", "title", "script", "style", "noscript", "svg", "iframe", "nav", "aside", "form", "template", "canvas"]


class ExtractionError(Exception):
    """The content could not be read. The message is safe to show to users."""


@dataclass
class ParsedPage:
    title: str
    text: str
    links: list[str] = field(default_factory=list)


def _clean_lines(text: str) -> str:
    lines, previous = [], None
    for raw in text.splitlines():
        line = re.sub(r"[ \t\xa0]+", " ", raw).strip()
        if line and line != previous:  # drop blanks and immediate repeats (menus, repeated labels)
            lines.append(line)
        previous = line or previous
    return "\n".join(lines)


def parse_html(html: str, base_url: str = "") -> ParsedPage:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    description = ""
    meta = soup.find("meta", attrs={"name": "description"})
    if meta and meta.get("content"):
        description = meta["content"].strip()

    # collect links first: navigation is useless as knowledge but is how the crawler finds pages
    links = [urljoin(base_url, a["href"]) for a in soup.find_all("a", href=True)]

    for tag in soup(STRIP_TAGS):
        tag.decompose()
    body = _clean_lines(soup.get_text("\n"))
    parts = [p for p in (title, description, body) if p]
    return ParsedPage(title=title, text="\n".join(parts), links=links)


def pdf_pages(file_obj) -> list[str]:
    try:
        reader = PdfReader(file_obj)
        if reader.is_encrypted:
            raise ExtractionError("This PDF is password protected.")
        return [(page.extract_text() or "") for page in reader.pages]
    except ExtractionError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError) as exc:
        raise ExtractionError("Could not read this PDF. It may be corrupted.") from exc


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return data.decode("latin-1", errors="replace")
