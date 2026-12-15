"""Read a PDF book, cut it into outline nodes and chunks, embed them and replace the chunks table.

Nodes follow the PDF outline; chunks are overlapping, paragraph-aligned pieces of a node's text.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import psycopg
import pypdf
import tiktoken
from pydantic_ai import Embedder

from agents.book_study.db import EMBED_MODEL

log = logging.getLogger(__name__)

EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]

SEP = " › "

# Top-level outline titles that are not study material (compared case-insensitively). Preface and epilogue are kept.
SKIP_TITLES = frozenset({
    "cover", "title page", "copyright", "table of contents", "contents", "index",
    "about the author", "about the authors", "colophon",
})

_QUOTES = {"‘": "'", "’": "'", "“": '"', "”": '"'}
_QUOTE_CLASS = {"'": "['‘’]", '"': '["“”]'}


# --- outline: page texts -> study nodes ---


@dataclass(frozen=True)
class OutlineEntry:
    title: str
    page: int  # 1-based
    depth: int  # 0 = chapter / top level


@dataclass(frozen=True)
class Node:
    path: str
    section_path: str
    chapter: str
    page_start: int
    page_end: int
    text: str


def _title_pattern(title: str) -> re.Pattern:
    """Regex for a heading: any whitespace (incl. line breaks) between words, either quote style, any case."""
    words = title.translate(str.maketrans(_QUOTES)).split()
    parts = ["".join(_QUOTE_CLASS.get(ch, re.escape(ch)) for ch in w) for w in words]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


def _heading_cut(pages: list[str], entry: OutlineEntry, search_from: int) -> tuple[int, int, int]:
    """(page index, cut offset, text-start offset) for the entry's heading on its start page.

    Not found: cut at search_from (page start, or just after the previous heading on the same page)."""
    p = entry.page - 1
    text = pages[p]
    m = _title_pattern(entry.title).search(text, search_from)
    if m is None:
        log.warning("heading %r not found on page %d; cutting at offset %d", entry.title, entry.page, search_from)
        return p, search_from, search_from
    eol = text.find("\n", m.end())
    return p, m.start(), len(text) if eol == -1 else eol + 1


def _slice(pages: list[str], start: tuple[int, int], end: tuple[int, int]) -> tuple[str, int]:
    """Text between two (page, offset) positions, pages joined by newlines, and the 0-based last page used."""
    (sp, so), (ep, eo) = start, end
    if eo == 0 and ep > sp:  # next heading opens a page: this node ends on the page before
        ep, eo = ep - 1, len(pages[ep - 1])
    if sp == ep:
        return pages[sp][so:eo], ep
    return "\n".join([pages[sp][so:], *pages[sp + 1:ep], pages[ep][:eo]]), ep


def build_nodes(pages: list[str], entries: list[OutlineEntry]) -> list[Node]:
    for e in entries:
        if not 1 <= e.page <= len(pages):
            raise ValueError(f"outline entry {e.title!r} points at page {e.page}, book has {len(pages)}")

    cuts = []  # (page index, cut offset, text-start offset) per entry
    for e in entries:
        prev = cuts[-1] if cuts else None
        search_from = prev[2] if prev and prev[0] == e.page - 1 else 0
        cuts.append(_heading_cut(pages, e, search_from))
    ends = [(p, cut) for p, cut, _ in cuts[1:]] + [(len(pages) - 1, len(pages[-1]))]

    nodes, stack, skipping = [], [], False
    for e, (p, _, start), end in zip(entries, cuts, ends):
        stack = stack[:e.depth] + [e.title]
        if e.depth == 0:
            skipping = " ".join(e.title.split()).lower() in SKIP_TITLES
        if skipping:
            continue
        text, last = _slice(pages, (p, start), end)
        text = text.strip()
        if not text:
            continue
        chapter = stack[0]
        nodes.append(Node(
            path=SEP.join(stack),
            section_path=f"{chapter}{SEP}Introduction" if e.depth == 0 else SEP.join(stack[:2]),
            chapter=chapter,
            page_start=e.page,
            page_end=last + 1,
            text=text,
        ))
    return nodes


# --- chunking ---


@cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")  # text-embedding-3-small's tokenizer


def _n_tokens(text: str) -> int:
    return len(_encoding().encode(text, disallowed_special=()))


def _last_true(lo: int, hi: int, ok: Callable[[int], bool]) -> int:
    """Largest i in [lo, hi] with ok(i), given ok is true up to some point and false after; lo must be ok."""
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid - 1)
    return lo


def _split_long(para: str, max_tokens: int) -> list[str]:
    """Cut a paragraph into pieces of at most max_tokens, at whitespace when possible, never mid-character."""
    pieces = []
    while _n_tokens(para) > max_tokens:
        end = _last_true(1, len(para), lambda i: _n_tokens(para[:i]) <= max_tokens)
        space = para.rfind(" ", 0, end + 1)
        end = space if space > 0 else end
        pieces.append(para[:end].strip())
        para = para[end:].strip()
    return [*pieces, para] if para else pieces


def _tail(text: str, overlap: int) -> str:
    """Longest suffix of text with at most `overlap` tokens, cut on a character boundary."""
    start = len(text) - _last_true(0, len(text), lambda n: _n_tokens(text[len(text) - n :]) <= overlap)
    return text[start:].strip()


def chunk_text(text: str, max_tokens: int = 500, overlap: int = 50) -> list[str]:
    """Pack whole paragraphs into chunks of at most max_tokens; each later chunk starts with the
    last `overlap` tokens of the previous chunk."""
    bodies: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        for piece in _split_long(para.strip(), max_tokens):
            joined = f"{bodies[-1]}\n\n{piece}" if bodies else ""
            if bodies and _n_tokens(joined) <= max_tokens:
                bodies[-1] = joined
            else:
                bodies.append(piece)

    chunks: list[str] = []
    for body in bodies:
        tail = _tail(chunks[-1], overlap) if chunks and overlap > 0 else ""
        while tail and _n_tokens(f"{tail} {body}") > max_tokens + overlap:
            tail = tail[1:]  # ponytail: char-by-char trim, only hit when seams re-tokenize longer
        chunks.append(f"{tail} {body}".strip())
    return chunks


# --- embeddings ---


# Built lazily so importing this module never touches credentials or the network.
@cache
def _embedder() -> Embedder:
    return Embedder(EMBED_MODEL)


async def embed_documents(texts: list[str]) -> list[list[float]]:
    result = await _embedder().embed_documents(texts)
    return [list(v) for v in result.embeddings]


async def embed_query(text: str) -> list[float]:
    result = await _embedder().embed_query(text)
    return list(result.embeddings[0])


# --- PDF -> chunks table ---


def read_pdf(path: Path) -> tuple[list[str], list[OutlineEntry]]:
    reader = pypdf.PdfReader(path)
    pages = [(page.extract_text() or "").replace("\x00", "") for page in reader.pages]  # Postgres text rejects NUL
    entries: list[OutlineEntry] = []

    def walk(items: list, depth: int) -> None:
        for item in items:
            if isinstance(item, list):  # children of the preceding entry
                walk(item, depth + 1)
            elif (page := reader.get_destination_page_number(item)) is None:
                log.warning("bookmark %r has no destination page; skipping it", item.title)
            else:
                entries.append(OutlineEntry(item.title, page + 1, depth))

    walk(reader.outline, 0)
    if not entries:
        raise ValueError("PDF has no bookmarks")
    return pages, entries


async def ingest(conn: psycopg.Connection, pdf: Path, embed: EmbedFn = embed_documents, batch: int = 100) -> int:
    """Replace all chunks with the book's; attempts are kept. Returns the chunk count."""
    rows = [
        (node.path, node.section_path, node.chapter, ord_, node.page_start, node.page_end, text)
        for node in build_nodes(*read_pdf(pdf))
        for ord_, text in enumerate(chunk_text(node.text))
    ]
    texts = [row[-1] for row in rows]
    vectors = [v for i in range(0, len(texts), batch) for v in await embed(texts[i:i + batch])]
    if len(vectors) != len(rows):
        raise ValueError(f"embedder returned {len(vectors)} vectors for {len(rows)} chunks")

    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM chunks")
        cur.executemany(
            "INSERT INTO chunks (node_path, section_path, chapter, ord, page_start, page_end, text, embedding) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            [(*row, vec) for row, vec in zip(rows, vectors)],
        )
    return len(rows)
