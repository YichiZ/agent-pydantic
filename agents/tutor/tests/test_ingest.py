import asyncio
import logging
import uuid
from pathlib import Path

import pypdf
import pytest
import tiktoken

from agents.tutor import db, ingest
from agents.tutor.ingest import OutlineEntry, build_nodes, chunk_text
from agents.tutor.tests.conftest import project, source_id, user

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


def run(conn, sid: uuid.UUID | None = None) -> int:
    sid = source_id(conn) if sid is None else sid
    return asyncio.run(ingest.ingest(conn, sid, Path("book.pdf"), embed=fake_embed, batch=2))


def test_ingest_stores_chunks_with_citations(conn):
    n = run(conn)
    rows = conn.execute(
        "SELECT node_path, section_path, section_key, url, chapter, page_start, page_end FROM chunks ORDER BY ord"
    ).fetchall()
    assert n == len(rows) == 3
    assert rows == [
        ("Alpha", "Alpha › Introduction", "Alpha › Introduction", None, "Alpha", 1, 1),
        ("Alpha › Alpha Part", "Alpha › Alpha Part", "Alpha › Alpha Part", None, "Alpha", 2, 2),
        ("Beta", "Beta › Introduction", "Beta › Introduction", None, "Beta", 3, 3),
    ]
    assert conn.execute("SELECT DISTINCT source_id FROM chunks").fetchall() == [(source_id(conn),)]


def test_reingest_one_source_keeps_other_sources(conn):
    pid = project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", ""), db.upsert_source(conn, pid, "B", "pdf", "")
    run(conn, a)
    run(conn, b)
    conn.execute("INSERT INTO attempts (user_id, source_id, section_key, section_path, question, user_answer, score, feedback) "
                 "VALUES (%s, %s, 'Alpha', 'Alpha', 'q', 'x', 1, 'f')", (user(conn), a))
    run(conn, a)
    assert conn.execute("SELECT count(*) FROM chunks WHERE source_id = %s", (b,)).fetchone()[0] > 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1


def test_ingest_rejects_non_pdf(conn):
    with pytest.raises(ValueError, match="not a PDF"):
        asyncio.run(ingest.ingest(conn, source_id(conn), Path("notes"), embed=fake_embed))


def test_reingest_replaces_chunks(conn):
    run(conn)
    assert run(conn) == 3
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 3


def test_reingest_keeps_attempts(conn):
    sid = db.upsert_source(conn, project(conn, "P"), "book", "pdf", "book.pdf")
    conn.execute("INSERT INTO attempts (user_id, source_id, section_key, section_path, question, user_answer, score, feedback) "
                 "VALUES (%s, %s, 'Alpha › Introduction', 'Alpha › Introduction', 'q', 'a', 1, 'f')", (user(conn), sid))
    run(conn, sid)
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


# --- outline ---


def by_title(nodes):
    return {n.path.split(" › ")[-1]: n for n in nodes}


def test_two_subsections_on_one_page():
    pages = ["Alpha\nalpha intro words\nAlpha One\nfirst words\nAlpha Two\nsecond words"]
    entries = [OutlineEntry("Alpha", 1, 0), OutlineEntry("Alpha One", 1, 1), OutlineEntry("Alpha Two", 1, 1)]
    nodes = by_title(build_nodes(pages, entries))
    assert len(nodes) == 3
    assert nodes["Alpha"].text == "alpha intro words"
    assert nodes["Alpha"].section_path == "Alpha › Introduction"
    assert nodes["Alpha One"].text == "first words"
    assert nodes["Alpha One"].path == "Alpha › Alpha One"
    assert nodes["Alpha One"].section_path == "Alpha › Alpha One"
    assert nodes["Alpha Two"].text == "second words"
    assert {n.chapter for n in nodes.values()} == {"Alpha"}


def test_node_spans_pages():
    pages = ["Beta\nbeta start", "beta middle", "beta end\nGamma\ngamma words"]
    entries = [OutlineEntry("Beta", 1, 0), OutlineEntry("Gamma", 3, 0)]
    beta = by_title(build_nodes(pages, entries))["Beta"]
    assert (beta.page_start, beta.page_end) == (1, 3)
    assert beta.text == "beta start\nbeta middle\nbeta end"


def test_section_path_rolls_up():
    pages = ["Delta\nd intro\nDelta Sub\nsub words\nDelta Deep\ndeep words"]
    entries = [OutlineEntry("Delta", 1, 0), OutlineEntry("Delta Sub", 1, 1), OutlineEntry("Delta Deep", 1, 2)]
    deep = by_title(build_nodes(pages, entries))["Delta Deep"]
    assert deep.path == "Delta › Delta Sub › Delta Deep"
    assert deep.section_path == "Delta › Delta Sub"


def test_a_books_parts_are_not_its_chapters():
    pages = ["Preface\nhello", "Part I. Basics\npart words\nChapter 1. Disks\ndisk words\nPlatters\nplatter words",
             "Part II. More\nChapter 2. Trees\ntree words", "Glossary\nterms"]
    entries = [OutlineEntry("Preface", 1, 0), OutlineEntry("Part I. Basics", 2, 0), OutlineEntry("Chapter 1. Disks", 2, 1),
               OutlineEntry("Platters", 2, 2), OutlineEntry("Part II. More", 3, 0), OutlineEntry("Chapter 2. Trees", 3, 1),
               OutlineEntry("Glossary", 4, 0)]
    assert [(n.chapter, n.section_path, n.path, n.text) for n in build_nodes(pages, entries)] == [
        ("Preface", "Preface › Introduction", "Preface", "hello"),
        ("Part I. Basics", "Part I. Basics › Introduction", "Part I. Basics", "part words"),
        ("Chapter 1. Disks", "Chapter 1. Disks › Introduction", "Chapter 1. Disks", "disk words"),
        ("Chapter 1. Disks", "Chapter 1. Disks › Platters", "Chapter 1. Disks › Platters", "platter words"),
        ("Chapter 2. Trees", "Chapter 2. Trees › Introduction", "Chapter 2. Trees", "tree words"),
        ("Glossary", "Glossary › Introduction", "Glossary", "terms")]


def test_same_named_chapters_of_two_parts_stay_apart():
    pages = ["Part 1\nOverview\none words", "Part 2\nOverview\ntwo words"]
    entries = [OutlineEntry("Part 1", 1, 0), OutlineEntry("Overview", 1, 1),
               OutlineEntry("Part 2", 2, 0), OutlineEntry("Overview", 2, 1)]
    assert [(n.chapter, n.text) for n in build_nodes(pages, entries)] == [
        ("Overview (Part 1)", "one words"), ("Overview (Part 2)", "two words")]


@pytest.mark.parametrize("title", ["Part", "Parts of Speech", "Part Time Work", "Partitioning", "Party 1", "Part of a Whole",
                                   "Part in Practice", "Chapter 1"])
def test_a_chapter_that_only_sounds_like_a_part_keeps_its_sections(title):
    pages = [f"{title}\nwords\nOne\none words"]
    nodes = build_nodes(pages, [OutlineEntry(title, 1, 0), OutlineEntry("One", 1, 1)])
    assert {n.chapter for n in nodes} == {title}


@pytest.mark.parametrize("title", ["Part I", "PART IV: Storage", "Part 2 - Queries", "Part Three. Scale", "Part\xa0III. Data"])
def test_part_headings(title):
    nodes = build_nodes([f"{title}\nOne\none words"], [OutlineEntry(title, 1, 0), OutlineEntry("One", 1, 1)])
    assert [n.chapter for n in nodes] == ["One"]


def test_heading_missing_falls_back_to_page_start(caplog):
    pages = ["Epsilon\nepsilon words", "orphan words on page two"]
    entries = [OutlineEntry("Epsilon", 1, 0), OutlineEntry("Vanished Heading", 2, 1)]
    with caplog.at_level(logging.WARNING):
        nodes = by_title(build_nodes(pages, entries))
    assert nodes["Epsilon"].text == "epsilon words"
    assert nodes["Vanished Heading"].text == "orphan words on page two"
    assert nodes["Vanished Heading"].page_start == 2
    assert "Vanished Heading" in caplog.text


def test_skip_titles_dropped():
    pages = ["Zeta\nzeta words", "Index\nterm one, 4\nSymbols\nterm two, 7"]
    entries = [OutlineEntry("Zeta", 1, 0), OutlineEntry("Index", 2, 0), OutlineEntry("Symbols", 2, 1)]
    nodes = build_nodes(pages, entries)
    assert [n.path for n in nodes] == ["Zeta"]
    assert nodes[0].text == "zeta words"


def test_wrapped_title_with_curly_quote_matches():
    pages = ["Eta\neta intro\nThe Writer’s\nLong Title\nbody words"]
    entries = [OutlineEntry("Eta", 1, 0), OutlineEntry("The Writer's Long Title", 1, 1)]
    nodes = by_title(build_nodes(pages, entries))
    assert nodes["Eta"].text == "eta intro"
    assert nodes["The Writer's Long Title"].text == "body words"


def test_heading_missing_after_earlier_heading_on_same_page(caplog):
    pages = ["Alpha\nalpha intro\nAlpha One\nfirst words\nsecond words"]
    entries = [OutlineEntry("Alpha", 1, 0), OutlineEntry("Alpha One", 1, 1), OutlineEntry("Renamed Two", 1, 1)]
    with caplog.at_level(logging.WARNING):
        nodes = by_title(build_nodes(pages, entries))
    assert nodes["Alpha"].text == "alpha intro"
    assert nodes["Renamed Two"].text == "first words\nsecond words"
    assert "Alpha One" not in nodes  # its text went to the fallback node; nothing duplicated
    assert "Renamed Two" in caplog.text


def test_epilogue_kept():
    pages = ["Zeta\nzeta words", "Epilogue\nclosing words"]
    nodes = build_nodes(pages, [OutlineEntry("Zeta", 1, 0), OutlineEntry("Epilogue", 2, 0)])
    assert [n.path for n in nodes] == ["Zeta", "Epilogue"]


# --- chunking ---


ENC = tiktoken.get_encoding("cl100k_base")


def n_tokens(text: str) -> int:
    return len(ENC.encode(text))


def paragraph(i: int, words: int = 60) -> str:
    return f"Para{i} " + " ".join(f"word{i}x{j}" for j in range(words))


def test_short_text_one_chunk():
    assert chunk_text("A short note about kettles.\n\nAnd a second line.") == [
        "A short note about kettles.\n\nAnd a second line."
    ]


def test_chunks_respect_max_tokens():
    huge = " ".join(f"blob{j}" for j in range(3000))  # one paragraph far over the limit
    text = "\n\n".join([paragraph(i) for i in range(30)] + [huge] + [paragraph(i) for i in range(30, 40)])
    chunks = chunk_text(text)
    assert len(chunks) > 5
    assert all(n_tokens(c) <= 500 + 50 for c in chunks)


def test_overlap_carried():
    chunks = chunk_text("\n\n".join(paragraph(i) for i in range(20)))
    assert len(chunks) >= 2
    tail = ENC.decode(ENC.encode(chunks[0])[-50:]).strip()
    assert chunks[1].startswith(tail)


def test_paragraph_boundaries_kept():
    paras = [paragraph(i) for i in range(20)]
    chunks = chunk_text("\n\n".join(paras))
    for prev, chunk in zip(chunks, chunks[1:]):
        tail = ENC.decode(ENC.encode(prev)[-50:]).strip()
        body = chunk[len(tail) :].lstrip()
        assert any(body.startswith(p) for p in paras), body[:40]


def test_empty_text_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("  \n\n \t\n") == []


def test_non_ascii_long_paragraph_not_corrupted():
    text = "“Quoted” — 漢字かな交じり文🙂🧪 " * 400 + "𠀋𡈽𡌛" * 300  # one paragraph, no blank lines
    for chunk in chunk_text(text):
        assert "�" not in chunk
        assert n_tokens(chunk) <= 550
    bodies = chunk_text(text, overlap=0)
    assert "".join("".join(bodies).split()) == "".join(text.split())


def test_heading_mentioned_in_prose_not_taken_as_heading():
    pages = ["Ch\nintro\nSetup\nWe skip testing here, more setup\nTesting\nreal test words"]
    entries = [OutlineEntry("Ch", 1, 0), OutlineEntry("Setup", 1, 1), OutlineEntry("Testing", 1, 1)]
    nodes = by_title(build_nodes(pages, entries))
    assert nodes["Setup"].text == "We skip testing here, more setup"
    assert nodes["Testing"].text == "real test words"


def test_ingest_with_no_text_keeps_current_book(conn, monkeypatch):
    run(conn)
    monkeypatch.setattr(ingest, "read_pdf", lambda path: (["", "", ""], ENTRIES))
    with pytest.raises(ValueError, match="no text"):
        run(conn)
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] > 0
