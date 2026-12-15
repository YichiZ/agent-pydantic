import asyncio
from pathlib import Path

import pypdf
import pytest

from agents.book_study import ingest
from agents.book_study.outline import OutlineEntry

PAGES = [
    "Alpha\nThe first chapter opens here.",
    "Alpha Part\nA section with some words about widgets.",
    "Beta\nThe second chapter talks about gadgets.",
]
ENTRIES = [OutlineEntry("Alpha", 1, 0), OutlineEntry("Alpha Part", 2, 1), OutlineEntry("Beta", 3, 0)]


async def fake_embed(texts: list[str]) -> list[list[float]]:
    return [[0.0] * 1536 for _ in texts]


@pytest.fixture(autouse=True)
def fake_pdf(monkeypatch):
    monkeypatch.setattr(ingest, "read_pdf", lambda path: (PAGES, ENTRIES))


def run(conn) -> int:
    return asyncio.run(ingest.ingest(conn, Path("book.pdf"), embed=fake_embed, batch=2))


def test_ingest_stores_chunks_with_citations(conn):
    n = run(conn)
    rows = conn.execute(
        "SELECT node_path, section_path, chapter, ord, page_start, page_end FROM chunks ORDER BY id").fetchall()
    assert n == len(rows) == 3
    assert rows == [
        ("Alpha", "Alpha › Introduction", "Alpha", 0, 1, 1),
        ("Alpha › Alpha Part", "Alpha › Alpha Part", "Alpha", 0, 2, 2),
        ("Beta", "Beta › Introduction", "Beta", 0, 3, 3),
    ]


def test_reingest_replaces_chunks(conn):
    run(conn)
    assert run(conn) == 3
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 3


def test_reingest_keeps_attempts(conn):
    conn.execute("INSERT INTO attempts (section_path, question, user_answer, score, feedback) "
                 "VALUES ('Alpha › Introduction', 'q', 'a', 1, 'f')")
    run(conn)
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1


def test_read_pdf_requires_outline(tmp_path, monkeypatch):
    monkeypatch.undo()  # use the real read_pdf
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=72, height=72)
    pdf = tmp_path / "blank.pdf"
    writer.write(pdf)
    with pytest.raises(ValueError, match="PDF has no bookmarks"):
        ingest.read_pdf(pdf)


def test_read_pdf_skips_bookmark_without_page(tmp_path, monkeypatch, caplog):
    monkeypatch.undo()  # use the real read_pdf
    writer = pypdf.PdfWriter()
    for _ in range(2):
        writer.add_blank_page(width=72, height=72)
    writer.add_outline_item(title="Kept", page_number=0)
    writer.add_outline_item(title="Dangling", page_number=1)
    pdf = tmp_path / "book.pdf"
    writer.write(pdf)
    real = pypdf.PdfReader.get_destination_page_number
    monkeypatch.setattr(pypdf.PdfReader, "get_destination_page_number",
                        lambda self, item: None if item.title == "Dangling" else real(self, item))
    _, entries = ingest.read_pdf(pdf)
    assert entries == [OutlineEntry("Kept", 1, 0)]
    assert "'Dangling' has no destination page" in caplog.text


def test_read_pdf_drops_nul_bytes(tmp_path, monkeypatch):
    monkeypatch.undo()  # use the real read_pdf
    writer = pypdf.PdfWriter()
    writer.add_blank_page(width=72, height=72)
    writer.add_outline_item(title="Only", page_number=0)
    pdf = tmp_path / "book.pdf"
    writer.write(pdf)
    monkeypatch.setattr(pypdf.PageObject, "extract_text", lambda self, *a, **k: "a\x00b")
    pages, _ = ingest.read_pdf(pdf)
    assert pages == ["ab"]  # Postgres text cannot hold NUL
