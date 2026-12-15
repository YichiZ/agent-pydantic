"""Read a PDF book, cut it into outline nodes and chunks, embed them and replace the chunks table."""

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path

import psycopg
import pypdf

from agents.book_study.chunk import chunk_text
from agents.book_study.models import embed_documents
from agents.book_study.outline import OutlineEntry, build_nodes

log = logging.getLogger(__name__)

EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]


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
