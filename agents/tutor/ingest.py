"""Read a PDF book, cut it into outline nodes and chunks, embed them and replace the chunks table.

Nodes follow the PDF outline; chunks are overlapping, paragraph-aligned pieces of a node's text.
"""

import bisect
import logging
import re
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import psycopg
import tiktoken
from pydantic_ai import Embedder

from agents.tutor import pdf_parse
from agents.tutor.db import EMBED_MODEL

log = logging.getLogger(__name__)

EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]

SEP = " › "

# Top-level outline titles that are not study material (compared case-insensitively). Preface and epilogue are kept.
SKIP_TITLES = frozenset({
    "cover", "title page", "copyright", "table of contents", "contents", "index",
    "about the author", "about the authors", "colophon",
})

# "Part I. Foundations", "PART 2: Storage", "Part Three": a group of chapters, not one.
_PART = re.compile(r"part\s+(\d+|[ivx]+|one|two|three|four|five|six|seven|eight|nine|ten)\b", re.IGNORECASE)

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
    page_start: int | None  # None: web page
    page_end: int | None
    text: str
    url: str | None = None
    section_key: str = ""  # empty: use section_path


def _title_pattern(title: str, line_start: bool) -> re.Pattern:
    """Regex for a heading: any whitespace (incl. line breaks) between words, either quote style, any case.

    line_start: only match where the title opens a line, so a mention in prose is not taken for the heading."""
    words = title.translate(str.maketrans(_QUOTES)).split()
    parts = ["".join(_QUOTE_CLASS.get(ch, re.escape(ch)) for ch in w) for w in words]
    prefix = r"(?m)^[ \t]*" if line_start else r"(?<!\w)"
    return re.compile(prefix + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


def _heading_cut(pages: list[str], entry: OutlineEntry, search_from: int) -> tuple[int, int, int]:
    """(page index, cut offset, text-start offset) for the entry's heading on its start page.

    Not found: cut at search_from (page start, or just after the previous heading on the same page)."""
    p = entry.page - 1
    text = pages[p]
    m = (_title_pattern(entry.title, line_start=True).search(text, search_from)
         or _title_pattern(entry.title, line_start=False).search(text, search_from))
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


def _chapters_of_parts(entries: list[OutlineEntry]) -> list[OutlineEntry]:
    """The outline with each Part's chapters moved to the top level; the Part keeps only its own opening text. Chapters
    of different Parts with the same title get the Part's name, so they don't become one chapter."""
    out, part = [], None
    for e in entries:
        if e.depth == 0:
            part = e.title if _PART.match(e.title) else None
            out.append((e, None))
        else:
            out.append((replace(e, depth=e.depth - 1), part) if part else (e, None))
    times = Counter(e.title for e, _ in out if e.depth == 0)
    return [replace(e, title=f"{e.title} ({part})") if part and e.depth == 0 and times[e.title] > 1 else e
            for e, part in out]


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
    for e, (p, _, start), end in zip(_chapters_of_parts(entries), cuts, ends):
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


def _split_long(para: str, max_tokens: int) -> list[str]:
    """Cut a paragraph into pieces of at most max_tokens, at whitespace when possible, never mid-character."""
    pieces = []
    while _n_tokens(para) > max_tokens:
        # Longest prefix within max_tokens: index of the first too-long prefix length in 1..len(para).
        end = bisect.bisect_left(range(1, len(para) + 1), True, key=lambda i: _n_tokens(para[:i]) > max_tokens)
        space = para.rfind(" ", 0, end + 1)
        end = space if space > 0 else end
        pieces.append(para[:end].strip())
        para = para[end:].strip()
    return [*pieces, para] if para else pieces


def _tail(text: str, overlap: int) -> str:
    """Longest suffix of text with at most `overlap` tokens, cut on a character boundary."""
    # Suffix lengths 0..len(text) that fit come first; the first misfit's index - 1 is the longest that fits.
    n = bisect.bisect_left(range(len(text) + 1), True, key=lambda n: _n_tokens(text[len(text) - n :]) > overlap) - 1
    start = len(text) - n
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
    pages, outline = pdf_parse.extract(path)
    if not outline:
        raise ValueError("PDF has no bookmarks")
    return pages, [OutlineEntry(*e) for e in outline]


Row = tuple[str, str | None, str, str, str, int | None, int | None, str]  # section_key, url, path, …, pages, text


def chunk_rows(nodes: list[Node]) -> list[Row]:
    """(section_key, url, node_path, section_path, chapter, page_start, page_end, text) per chunk, in reading order."""
    return [
        (node.section_key or node.section_path, node.url, node.path, node.section_path, node.chapter,
         node.page_start, node.page_end, text)
        for node in nodes
        for text in chunk_text(node.text)
    ]


async def ingest(conn: psycopg.Connection, source_id: uuid.UUID, path: Path, embed: EmbedFn = embed_documents,
                 batch: int = 100) -> int:
    """Replace one source's chunks; other sources and all attempts are kept. Returns the chunk count."""
    if path.is_dir():
        from agents.tutor import web  # lazy: web imports Node from here

        nodes = web.read_nodes(path)
    elif path.suffix.lower() == ".pdf":
        nodes = build_nodes(*read_pdf(path))
    else:
        raise ValueError("not a PDF or a folder of captured pages")
    rows = chunk_rows(nodes)
    if not rows:  # e.g. a scanned PDF: keep the current chunks rather than wipe them
        raise ValueError(f"no text extracted from {path}")
    texts = [row[-1] for row in rows]
    vectors = [v for i in range(0, len(texts), batch) for v in await embed(texts[i:i + batch])]
    if len(vectors) != len(rows):
        raise ValueError(f"embedder returned {len(vectors)} vectors for {len(rows)} chunks")

    with conn.transaction(), conn.cursor() as cur:
        cur.execute("DELETE FROM chunks WHERE source_id = %s", (source_id,))
        cur.executemany(
            "INSERT INTO chunks (source_id, ord, section_key, url, node_path, section_path, chapter, page_start, page_end, "
            "text, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [(source_id, i, *row, vec) for i, (row, vec) in enumerate(zip(rows, vectors))],
        )
        cur.execute("UPDATE sources SET meta = meta || jsonb_build_object('passages', %s::int) WHERE id = %s",
                    (len(rows), source_id))
    return len(rows)
