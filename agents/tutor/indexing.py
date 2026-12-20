"""Indexing a user's uploaded PDFs and links (design doc §5): the server's /index runs `index_sources` after answering
202.

Per source: claim it (the lease), then either download the PDF through the signed URL the tutor-index Edge Function
minted and parse it in a subprocess, or read the link's page, which the Edge Function fetched and sent (links.py:
extraction, snapshot, whose size is checked against file storage); chunk, reserve knowledge base space before any
embedding, embed and stage in batches, upload a link's snapshot through its signed upload URL, then commit (the
version swap). Any failure fails the source with a reason the Knowledge Base shows. When a batch leaves nothing
pending in a project, its two starter prompts are refreshed from the catalog (§5.6).
"""

import asyncio
import json
import logging
import re
import sys
import tempfile
from collections.abc import Awaitable, Callable
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

import httpx
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator
from pydantic_ai import Agent

from agents.tutor import ingest, links
from agents.tutor import store as stores
from agents.tutor.db import CHAT_MODEL
from agents.tutor.ingest import Node, OutlineEntry

MAX_FILE_BYTES = 25 * 1024 * 1024  # the bucket's file size limit
PAGE_MAX_CHARS = 5 * 1024 * 1024  # the Edge Function's 5 MB page cap; decoding never yields more characters than bytes
PARSE_TIMEOUT_S = 60
DOWNLOAD_TIMEOUT_S = 60
UPLOAD_TIMEOUT_S = 60
PASSAGE_ESTIMATE_BYTES = 10 * 1024  # §4.5.1: reserve passages × 10 KB before embedding
EMBED_BATCH = 100
PAGES_PER_GROUP = 5
MIN_TEXT = 50  # non-space characters; fewer means a scanned PDF
GENERAL_STARTERS = ("Quiz me on one idea", "Summarize the key ideas, with sources", "Explain the hardest idea simply")
PROMPT_MAX = 80
PARSE_SCRIPT = Path(__file__).with_name("pdf_parse.py")
HEADING = re.compile(r"^\s{0,3}#{1,3}\s+(\S.*?)\s*#*\s*$")

Embed = Callable[[list[str]], Awaitable[list[list[float]]]]
log = logging.getLogger(__name__)


class IndexSource(BaseModel):
    id: UUID
    kind: Literal["pdf"]
    get_url: str = Field(pattern=r"^https?://")  # a signed Storage URL, minted by the Edge Function
    byte_size: int = Field(ge=0, le=MAX_FILE_BYTES)  # the object's real size in Storage


class LinkPage(BaseModel):
    """The link's page as the Edge Function fetched it (_shared/fetch.ts): 5 MB at most, decoded."""
    url: str = Field(pattern=r"^https://", max_length=8192)  # after redirects
    content_type: Literal["text/html", "text/plain", "application/xhtml+xml"]
    text: str = Field(max_length=PAGE_MAX_CHARS)


class LinkSource(BaseModel):
    """A user's link (step 6): its URL, a signed upload URL for the snapshot at {uid}/{id}.md, and either the page or
    why the Edge Function couldn't fetch it (a meta.error code: blocked_address, http_404, timeout, ...)."""
    id: UUID
    kind: Literal["web"]
    origin: str = Field(pattern=r"^https://", max_length=2048)
    put_url: str = Field(pattern=r"^https?://")
    page: LinkPage | None = None
    error: str | None = Field(None, pattern=r"^[a-z0-9_]{1,40}$")

    @model_validator(mode="after")
    def page_or_error(self) -> "LinkSource":
        if (self.page is None) == (self.error is None):
            raise ValueError("send either page or error")
        return self


class IndexIn(BaseModel):
    user_id: UUID
    sources: list[Annotated[IndexSource | LinkSource, Field(discriminator="kind")]] = Field(min_length=1, max_length=20)


class Failed(Exception):
    """Fails the source with this meta.error code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- parsing (§5.2) ---


async def parse_pdf(path: Path) -> tuple[list[str], list[OutlineEntry]]:
    """Page texts and bookmarks, read by pdf_parse.py in a subprocess with no environment (so no secrets) and a 60 s
    limit."""
    proc = await asyncio.create_subprocess_exec(sys.executable, "-I", str(PARSE_SCRIPT), str(path), env={},
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), PARSE_TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise Failed("timeout") from None
    try:
        parsed = json.loads(out)
    except ValueError:
        raise Failed("unreadable") from None  # crashed or killed (e.g. out of memory)
    if "error" in parsed:
        raise Failed(parsed["error"])
    return parsed["pages"], [OutlineEntry(t, p, d) for t, p, d in parsed["outline"]]


def page_nodes(pages: list[str]) -> list[Node]:
    """No bookmarks and no headings: groups of 5 pages, "Pages 1–5", so citations and quiz sections still work."""
    nodes = []
    for start in range(0, len(pages), PAGES_PER_GROUP):
        group = pages[start:start + PAGES_PER_GROUP]
        if text := "\n".join(group).strip():
            end = start + len(group)
            title = f"Pages {start + 1}–{end}" if end > start + 1 else f"Page {end}"
            nodes.append(Node(title, title, title, start + 1, end, text))
    return nodes


def heading_nodes(pages: list[str]) -> list[Node]:
    """Markdown-style headings ("# Title", "## Title") in the text: one chapter per heading, text before the first one
    as "Introduction". Fewer than 2 headings: []."""
    sections: list[list[Any]] = [["Introduction", 1, 1, []]]  # title, first page, last page, lines
    for p, page in enumerate(pages, start=1):
        for line in page.splitlines():
            if m := HEADING.match(line):
                sections.append([m.group(1), p, p, []])
            else:
                sections[-1][2] = p
                sections[-1][3].append(line)
    if len(sections) < 3:
        return []
    return [Node(title, title, title, first, last, text) for title, first, last, lines in sections
            if (text := "\n".join(lines).strip())]


def pdf_nodes(pages: list[str], outline: list[OutlineEntry]) -> tuple[str, list[Node]]:
    """(parse_mode, nodes): bookmarks as today's ingest reads them, else headings, else page groups. No text: no_text."""
    if sum(len(re.sub(r"\s", "", p)) for p in pages) < MIN_TEXT:
        raise Failed("no_text")
    if outline:
        try:
            if nodes := ingest.build_nodes(pages, outline):
                return "bookmarks", nodes
        except ValueError:
            log.warning("bookmarks point outside the PDF; falling back")
    if nodes := heading_nodes(pages):
        return "headings", nodes
    return "pages", page_nodes(pages)


# --- the job ---


async def download(url: str) -> bytes:
    """The file behind a signed URL, refused past the bucket's 25 MB."""
    async with httpx.AsyncClient(timeout=DOWNLOAD_TIMEOUT_S, follow_redirects=False) as http:
        async with http.stream("GET", url) as r:
            if r.status_code in (400, 404):  # Storage answers 400 for a missing object
                raise Failed("no_file")
            r.raise_for_status()
            data = bytearray()
            async for part in r.aiter_bytes():
                data += part
                if len(data) > MAX_FILE_BYTES:
                    raise Failed("too_big")
            return bytes(data)


async def put_snapshot(url: str, data: bytes) -> None:
    """Uploads a link's snapshot through its signed upload URL (upsert, so a Refresh replaces it)."""
    async with httpx.AsyncClient(timeout=UPLOAD_TIMEOUT_S, follow_redirects=False) as http:
        r = await http.put(url, content=data, headers={"content-type": "text/markdown; charset=utf-8",
                                                        "x-upsert": "true"})
        r.raise_for_status()


async def pdf_job(source: IndexSource, fetch: Callable[[str], Awaitable[bytes]]) -> tuple[str, list[Node]]:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "file.pdf"
        path.write_bytes(await fetch(source.get_url))
        return pdf_nodes(*await parse_pdf(path))


async def link_job(store: stores.Store, source: LinkSource, lease: str) -> tuple[str, list[Node], bytes]:
    """(parse_mode, nodes, snapshot bytes) once the snapshot fits file storage, else Failed (the fetch's reason,
    needs_login, no_storage)."""
    if source.page is None:
        raise Failed(source.error or "failed")
    page = source.page
    extracted, md = await run_in_threadpool(links.read_page, page.url, page.content_type, page.text)
    data = md.encode()
    if not await run_in_threadpool(store.record_snapshot, source.id, lease, len(data), extracted.title):
        raise Failed("no_storage")  # already failed by record_snapshot
    return extracted.mode, links.snapshot_nodes(md), data


async def index_one(store: stores.Store, user_id: UUID, source: IndexSource | LinkSource, embed: Embed,
                    fetch: Callable[[str], Awaitable[bytes]] = download,
                    put: Callable[[str, bytes], Awaitable[None]] | None = None) -> dict[str, Any] | None:
    """Indexes one source; the commit's {"project_id", "busy"}, or None if it wasn't claimed or failed."""
    real_size = source.byte_size if isinstance(source, IndexSource) else None
    claim = await run_in_threadpool(store.claim_source, source.id, user_id, real_size)
    if not claim or not claim["claimed"]:
        return None
    lease = claim["lease"]
    try:
        snapshot = b""
        if isinstance(source, IndexSource):
            mode, nodes = await pdf_job(source, fetch)
        else:
            mode, nodes, snapshot = await link_job(store, source, lease)
        rows = ingest.chunk_rows(nodes)
        if not rows:
            raise Failed("no_text")
        if not await run_in_threadpool(store.reserve_source_bytes, source.id, lease, len(rows) * PASSAGE_ESTIMATE_BYTES):
            return None  # failed as too_big, before anything was embedded
        for start in range(0, len(rows), EMBED_BATCH):
            batch = rows[start:start + EMBED_BATCH]
            vectors = await embed([r[-1] for r in batch])
            if len(vectors) != len(batch):
                raise ValueError(f"embedder returned {len(vectors)} vectors for {len(batch)} passages")
            await run_in_threadpool(store.stage_source_chunks, source.id, lease, [
                passage(start + i, row, vec) for i, (row, vec) in enumerate(zip(batch, vectors))])
        if isinstance(source, LinkSource):
            await (put or put_snapshot)(source.put_url, snapshot)
        return await run_in_threadpool(store.commit_source_index, source.id, lease, {"parse_mode": mode})
    except Exception as e:
        known = isinstance(e, Failed | links.LinkFailed)
        code = e.code if known else "failed"
        if not known:
            log.exception("indexing source %s failed", source.id)
        try:
            await run_in_threadpool(store.fail_source, source.id, lease, code)
        except Exception:
            log.exception("cannot fail source %s", source.id)  # stale after 5 min; Retry claims it again
        return None


def passage(ord_: int, row: ingest.Row, vec: list[float]) -> dict[str, Any]:
    section_key, url, node_path, section_path, chapter, page_start, page_end, text = row
    return {"ord": ord_, "section_key": section_key, "url": url, "node_path": node_path, "section_path": section_path,
            "chapter": chapter, "page_start": page_start, "page_end": page_end, "text": text,
            "embedding": json.dumps([float(x) for x in vec], separators=(",", ":"))}


async def index_sources(store: stores.Store, body: IndexIn, embed: Embed | None = None,
                        fetch: Callable[[str], Awaitable[bytes]] | None = None) -> None:
    """The background job behind /index: each source in turn, then the starter prompts of every project left with
    nothing pending. Closes the store."""
    embed, fetch = embed or ingest.embed_documents, fetch or download  # looked up per call, so tests can swap them
    try:
        idle: set[UUID] = set()
        for source in body.sources:
            done = await index_one(store, body.user_id, source, embed, fetch)
            if done and done["busy"] == 0:
                idle.add(UUID(str(done["project_id"])))
        for project_id in idle:
            await refresh_starter_prompts(store, project_id)
    finally:
        store.close()


# --- starter prompts (§5.6) ---


@cache
def prompt_agent() -> Agent[None, list[str]]:
    return Agent(CHAT_MODEL, output_type=list[str], defer_model_check=True, instructions=(
        "Write exactly 2 short questions (each at most 80 characters) a learner could ask to start studying this "
        "project's sources, specific to their topics. They must differ from these general starters: "
        + "; ".join(GENERAL_STARTERS) + ". Reply with the 2 questions only."))


def clean_prompts(raw: list[Any]) -> list[str]:
    """Strings only, trimmed, at most 80 characters, deduplicated, not a general starter; the first 2."""
    seen = {g.lower() for g in GENERAL_STARTERS}
    out = []
    for p in raw:
        if isinstance(p, str) and (p := " ".join(p.split())) and len(p) <= PROMPT_MAX and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out[:2]


async def refresh_starter_prompts(store: stores.Store, project_id: UUID) -> None:
    """Two new project starter prompts from the catalog (source names and chapters, no passage text); on fewer than 2
    good ones, or any failure, the old prompts stay."""
    try:
        catalog = await run_in_threadpool(store.catalog, project_id)
        if not catalog.sources:
            return
        lines = [f"Sources: {', '.join(catalog.sources)}", f"Chapters: {'; '.join(catalog.chapters()[:60])}"]
        result = await prompt_agent().run("\n".join(lines))
        prompts = clean_prompts(result.output)
        if len(prompts) == 2:
            await run_in_threadpool(store.set_starter_prompts, project_id, prompts)
    except Exception:
        log.exception("cannot refresh the starter prompts of project %s", project_id)

