"""A user's link, from URL to study nodes (design doc §5.3): fetch it through the SSRF guard, extract the article
cheapest first (trafilatura on the fetched bytes, then a Playwright render, then the crawl agent), and keep the
result as a Markdown snapshot with the front matter web.py reads, so Download, Refresh and citations work like a
lesson's. `meta.parse_mode` records which step worked: 'web', 'web_rendered' or 'web_agent'.
"""

import logging
import os
import re
import tempfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

import trafilatura
import yaml

from agents.tutor import fetch, link_browser
from agents.tutor.ingest import Node
from agents.tutor.web import _page_nodes

MIN_TEXT = 200  # characters: less means the step didn't find the article
TITLE_MAX = 200  # a source name's limit
# The site-wide daily cap (server.py's TUTOR_DAILY_LIMIT) also counts the crawl agent's runs (§5.3).
DAILY_LIMIT = int(os.environ.get("TUTOR_DAILY_LIMIT", "1000"))

log = logging.getLogger(__name__)
Render = Callable[[str], Awaitable[str]]
Crawl = Callable[[str], Awaitable[tuple[str, str]]]
CrawlAllowed = Callable[[], Awaitable[bool]]


class LinkFailed(Exception):
    """Fails the source with this meta.error code (indexing.Failed's codes, plus the fetch reasons)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Extracted:
    mode: str  # web | web_rendered | web_agent
    title: str
    text: str  # Markdown


def error_code(e: fetch.FetchError) -> str:
    """meta.error for a fetch failure: the reason, except the page's own 5 MB (page_too_big, not the knowledge base's
    too_big) and HTTP errors with their status (http_403)."""
    if e.reason == "too_big":
        return "page_too_big"
    if e.reason == "http_error" and e.status:
        return f"http_{e.status}"
    return e.reason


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


async def extract(page: fetch.Fetched, render: Render, crawl: Crawl, crawl_allowed: CrawlAllowed) -> Extracted:
    """The cheapest step whose text is at least 200 characters, else needs_login. A plain-text page is its own text.
    A render or crawl that breaks counts as thin, so the next step still runs."""
    url = page.url
    if page.content_type == "text/plain":
        text = page.text.strip()
        if len(text) >= MIN_TEXT:
            return Extracted("web", clean_title(None, url), text)
        raise LinkFailed("needs_login")
    title, text = trafilatura_text(page.text, url)
    if len(text) >= MIN_TEXT:
        return Extracted("web", clean_title(title, url), text)
    try:
        title2, text = trafilatura_text(await render(url), url)
        if len(text) >= MIN_TEXT:
            return Extracted("web_rendered", clean_title(title2 or title, url), text)
    except Exception:
        log.warning("rendering %s failed", url, exc_info=True)
    if await crawl_allowed():
        try:
            html, said = await crawl(url)
            title3, text = trafilatura_text(html, url)
            text = text if len(text) >= MIN_TEXT else said
            if len(text) >= MIN_TEXT:
                return Extracted("web_agent", clean_title(title3 or title, url), text)
        except Exception:
            log.warning("crawling %s failed", url, exc_info=True)
    raise LinkFailed("needs_login")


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


async def read_link(url: str, render: Render = link_browser.render, crawl: Crawl = link_browser.crawl,
                    crawl_allowed: CrawlAllowed | None = None,
                    fetch_page: Callable[[str], Awaitable[fetch.Fetched]] = fetch.fetch_page) -> tuple[Extracted, str]:
    """(what was extracted, the snapshot), or LinkFailed with the reason."""
    try:
        page = await fetch_page(url)
    except fetch.FetchError as e:
        raise LinkFailed(error_code(e)) from None
    extracted = await extract(page, render, crawl, crawl_allowed or _always)
    return extracted, snapshot(extracted, page.url)


async def _always() -> bool:
    return True
