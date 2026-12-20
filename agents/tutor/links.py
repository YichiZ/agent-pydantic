"""A user's link, from page to study nodes (design doc §5.3): the tutor-index Edge Function fetches the page (the
Daytona sandbox never goes to the open web) and sends its text; here trafilatura extracts the article, which is kept
as a Markdown snapshot with the front matter web.py reads, so Download, Refresh and citations work like a lesson's.
A page trafilatura can't read (a login, a cookie wall, or an article its scripts build) fails as needs_login.
"""

import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import trafilatura
import yaml

from agents.tutor.ingest import Node
from agents.tutor.web import _page_nodes

MIN_TEXT = 200  # characters: less means trafilatura didn't find the article
TITLE_MAX = 200  # a source name's limit


class LinkFailed(Exception):
    """Fails the source with this meta.error code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Extracted:
    mode: str  # meta.parse_mode: always "web" (JS rendering and the crawl agent went with the sandbox's browser)
    title: str
    text: str  # Markdown


def clean_title(raw: str | None, url: str) -> str:
    """One line, no brackets (citations are [Source › path]), at most 200 characters; the host name if empty."""
    title = " ".join(re.sub(r"[\[\]`]", "", raw or "").split())[:TITLE_MAX].strip()
    return title or (urlsplit(url).hostname or "Link")


def tidy(markdown: str) -> str:
    """trafilatura's Markdown without its leading H1 (the snapshot adds the title) and with no brackets in headings,
    which become citation paths ([Source › path])."""
    lines = markdown.strip().splitlines()
    if lines and lines[0].startswith("# "):
        lines = lines[1:]
    return "\n".join(re.sub(r"\\?[\[\]]", "", ln) if ln.startswith("#") else ln for ln in lines).strip()


def trafilatura_text(html: str, url: str) -> tuple[str, str]:
    """(title, Markdown article text) from HTML, by trafilatura alone (never its own fetcher); ('', '') if none."""
    text = trafilatura.extract(html, url=url, output_format="markdown", include_comments=False, include_tables=True)
    meta = trafilatura.extract_metadata(html, default_url=url)
    return (meta.title if meta and meta.title else ""), tidy(text or "")


def extract(url: str, content_type: str, text: str) -> Extracted:
    """The article if it has at least 200 characters, else needs_login. A plain-text page is its own text."""
    if content_type == "text/plain":
        title, article = "", text.strip()
    else:
        title, article = trafilatura_text(text, url)
    if len(article) < MIN_TEXT:
        raise LinkFailed("needs_login")
    return Extracted("web", clean_title(title, url), article)


def safe_url(url: str) -> str:
    """The URL with characters that would end a Markdown link target ([..](url)) escaped."""
    return quote(url, safe=":/?#[]@!$&'*+,;=%~-._")


def snapshot(e: Extracted, url: str, captured_at: datetime | None = None) -> str:
    """The Markdown file kept in Storage: front matter (title, url, captured_at), then the article."""
    meta = {"title": e.title, "url": safe_url(url),
            "captured_at": (captured_at or datetime.now(UTC)).isoformat(timespec="seconds")}
    return f"---\n{yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)}---\n\n# {e.title}\n\n{e.text}\n"


def snapshot_nodes(md: str) -> list[Node]:
    """The snapshot's study nodes, as web.py reads a captured lesson: the title, then one node per heading."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "snapshot.md"
        path.write_text(md, encoding="utf-8")
        return _page_nodes(path)


def read_page(url: str, content_type: str, text: str) -> tuple[Extracted, str]:
    """(what was extracted, the snapshot), or LinkFailed. `url` is the page's own, after redirects."""
    extracted = extract(url, content_type, text)
    return extracted, snapshot(extracted, url)
