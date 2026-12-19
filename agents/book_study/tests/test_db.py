import random

import psycopg
import pytest

from agents.book_study import db
from agents.book_study.db import Hit, Section, mastery, pick_section, record_attempt, rrf, search
from agents.book_study.tests.conftest import source_id

def test_init_db_creates_tables(conn):
    db.init_db(conn)  # idempotent on top of the fixture's reset
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO attempts (source_id, section_key, section_path, question, user_answer, score, feedback) "
            "VALUES (%s, '1', '1', 'q', 'a', 3, 'f')", (source_id(conn),))


# --- projects and sources ---


def test_create_and_resolve_project(conn):
    pid = db.create_project(conn, "System design")
    assert db.project_id(conn, "System design") == pid
    assert db.project_id(conn, None) == pid  # only one project
    db.create_project(conn, "Other")
    with pytest.raises(ValueError, match="System design"):
        db.project_id(conn, None)  # ambiguous: lists names
    with pytest.raises(ValueError, match="Other"):
        db.project_id(conn, "Nope")  # unknown: lists names
    with pytest.raises(ValueError):
        db.create_project(conn, "Other")
    assert db.list_projects(conn) == [("Other", 0), ("System design", 0)]


def test_project_id_none_with_no_projects(conn):
    with pytest.raises(ValueError):
        db.project_id(conn, None)


def test_upsert_source_keeps_id(conn):
    pid = db.create_project(conn, "P")
    a = db.upsert_source(conn, pid, "Book", "pdf", "a.pdf")
    assert db.upsert_source(conn, pid, "Book", "pdf", "b.pdf") == a
    assert conn.execute("SELECT origin FROM sources WHERE id = %s", (a,)).fetchone()[0] == "b.pdf"
    assert db.list_projects(conn) == [("P", 1)]


def test_remove_source_cascades(conn):
    add(conn, "Ch1 › Basics", "Invented gears.", unit(0))  # files under project "Test", source "Book"
    pid, sid = db.project_id(conn, "Test"), source_id(conn)
    record_attempt(conn, sid, "Ch1 › Basics", "Ch1 › Basics", "Q?", "A.", 1, "ok")
    assert conn.execute("SELECT count(*) FROM attempts WHERE source_id = %s", (sid,)).fetchone()[0] == 1
    db.remove_source(conn, pid, "Book")
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
    with pytest.raises(ValueError):
        db.remove_source(conn, pid, "Book")


# Exact SCHEMA before projects (git show d031a46:agents/book_study/db.py).
OLD_SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (id serial PRIMARY KEY, node_path text NOT NULL, section_path text NOT NULL,
  chapter text NOT NULL, page_start int NOT NULL, page_end int NOT NULL, text text NOT NULL,
  embedding vector(1536) NOT NULL, tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS attempts (id serial PRIMARY KEY, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT now(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
-- No vector index: ~1,500 rows, an exact scan is fast.
"""


def test_migrates_single_book_schema(conn):
    conn.execute("DROP TABLE IF EXISTS chunks, attempts, sources, projects")
    conn.execute(OLD_SCHEMA)
    for section in ("Ch1 › Basics", "Ch2 › Tuning"):
        conn.execute(
            "INSERT INTO chunks (node_path, section_path, chapter, page_start, page_end, text, embedding) "
            "VALUES (%s, %s, 'Ch', 1, 1, 'Invented filler.', %s::vector)", (section, section, unit(0)))
    conn.execute("INSERT INTO attempts (section_path, question, user_answer, score, feedback) "
                 "VALUES ('Ch1 › Basics', 'q', 'a', 1, 'f')")
    db.init_db(conn)
    pid = db.project_id(conn, "AI engineering")
    assert db.list_projects(conn) == [("AI engineering", 1)]
    assert conn.execute("SELECT name, kind, origin FROM sources WHERE project_id = %s", (pid,)).fetchall() == [
        ("AI Engineering", "pdf", "")]
    assert conn.execute(
        "SELECT count(*) FROM chunks WHERE source_id IS NOT NULL AND section_key = section_path").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM attempts WHERE source_id IS NOT NULL").fetchone()[0] == 1
    with pytest.raises(psycopg.errors.NotNullViolation):
        conn.execute("INSERT INTO attempts (section_path, question, user_answer, score, feedback) "
                     "VALUES ('x', 'q', 'a', 1, 'f')")
    db.init_db(conn)  # idempotent
    assert db.list_projects(conn) == [("AI engineering", 1)]
    sid = source_id_of(conn, pid)
    assert mastery(conn, pid) == {Section(sid, "AI Engineering", "Ch1 › Basics", "Ch1 › Basics"): 1.0,
                                  Section(sid, "AI Engineering", "Ch2 › Tuning", "Ch2 › Tuning"): None}
    db.remove_source(conn, pid, "AI Engineering")  # the added foreign keys cascade
    assert conn.execute("SELECT (SELECT count(*) FROM chunks) + (SELECT count(*) FROM attempts)").fetchone()[0] == 0


# --- search ---


DIM = 1536


def unit(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def add(conn, section_path: str, text: str, vec: list[float], page: int = 1) -> None:
    conn.execute(
        "INSERT INTO chunks (source_id, section_key, node_path, section_path, chapter, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (source_id(conn), section_path, section_path, section_path, section_path.split(" › ")[0], page, page, text, vec),
    )


def book_pid(conn) -> int:
    """Project "Test", which holds source "Book"."""
    source_id(conn)
    return db.project_id(conn, "Test")


def source_id_of(conn, pid: int) -> int:
    return conn.execute("SELECT id FROM sources WHERE project_id = %s", (pid,)).fetchone()[0]


def by_path(m: dict) -> dict:
    return {s.section_path: v for s, v in m.items()}


def test_rrf_prefers_items_in_both_lists():
    assert rrf([[1, 2], [3, 2]]) == [2, 1, 3]


def test_search_keyword_leg_finds_exact_term(conn):
    add(conn, "Ch1 › Basics", "Widgets are assembled from small gears.", unit(0), page=3)
    add(conn, "Ch2 › Tuning", "LoRA adapters fine-tune a frozen model cheaply.", unit(1), page=7)
    hits = search(conn, book_pid(conn), "LoRA", unit(2), k=1)
    assert hits == [Hit("Ch2 › Tuning", "Ch2 › Tuning", 7, 7, "LoRA adapters fine-tune a frozen model cheaply.", "Book",
                        None)]


def test_search_vector_leg_works_with_stopword_query(conn):
    add(conn, "Ch1 › Basics", "Widgets are assembled from small gears.", unit(0))
    add(conn, "Ch2 › Tuning", "Gadgets hum quietly.", unit(1))
    assert [h.section_path for h in search(conn, book_pid(conn), "the", unit(1), k=1)] == ["Ch2 › Tuning"]


def test_search_section_prefix_filters(conn):
    add(conn, "Ch1 › Basics", "Gears turn widgets.", unit(0))
    add(conn, "Ch2 › Tuning", "Gears turn gadgets.", unit(1))
    add(conn, "Ch1_x › Odd", "Gears turn sprockets.", unit(2))
    hits = search(conn, book_pid(conn), "gears", unit(0), section_prefix="Ch2")
    assert [h.section_path for h in hits] == ["Ch2 › Tuning"]
    # `_` is literal, so "Ch1_" does not match "Ch1 ›".
    assert [h.section_path for h in search(conn, book_pid(conn), "gears", unit(0), section_prefix="Ch1_")] == ["Ch1_x › Odd"]


def test_search_empty_db_returns_empty(conn):
    assert search(conn, book_pid(conn), "anything", unit(0)) == []


# --- mastery ---


VEC = [0.0] * 1535 + [1.0]


def add_section(conn, section_path: str) -> None:
    conn.execute(
        "INSERT INTO chunks (source_id, section_key, node_path, section_path, chapter, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, %s, %s, 1, 1, 'Invented filler text.', %s::vector)",
        (source_id(conn), section_path, section_path, section_path, section_path.split(" › ")[0], VEC),
    )


def attempt(conn, section_path: str, score: int) -> None:
    record_attempt(conn, source_id(conn), section_path, section_path, "Q?", "A.", score, "ok")


def test_mastery_last_three_only(conn):
    add_section(conn, "Ch1 › Basics")
    for s in (0, 0, 2, 2, 1):  # oldest first; last three are 2, 2, 1
        attempt(conn, "Ch1 › Basics", s)
    assert by_path(mastery(conn, book_pid(conn))) == {"Ch1 › Basics": pytest.approx(5 / 3)}


def test_unseen_is_none(conn):
    add_section(conn, "Ch1 › Basics")
    add_section(conn, "Ch2 › Tuning")
    attempt(conn, "Ch1 › Basics", 2)
    assert by_path(mastery(conn, book_pid(conn))) == {"Ch1 › Basics": 2.0, "Ch2 › Tuning": None}


def test_orphan_attempts_hidden(conn):
    add_section(conn, "Ch1 › Basics")
    conn.execute("INSERT INTO attempts (source_id, section_key, section_path, question, user_answer, score, feedback) "
                 "VALUES (%s, 'Gone › Old', 'Gone › Old', 'Q?', 'A.', 0, 'ok')", (source_id(conn),))
    assert by_path(mastery(conn, book_pid(conn))) == {"Ch1 › Basics": None}
    assert pick_section(conn, book_pid(conn), "Gone", random.Random(0)) is None


def test_pick_section_favours_weak(conn):
    add_section(conn, "Ch1 › Weak")
    add_section(conn, "Ch2 › Strong")
    attempt(conn, "Ch1 › Weak", 0)
    for _ in range(3):
        attempt(conn, "Ch2 › Strong", 2)
    rng = random.Random(42)
    picks = [pick_section(conn, book_pid(conn), None, rng).section_path for _ in range(1000)]
    assert picks.count("Ch1 › Weak") > 700


def test_pick_section_respects_scope(conn):
    for p in ("Ch1 › Basics", "Ch1 › Gears", "Ch2 › Tuning", "Ch3 › Ch1 recap"):
        add_section(conn, p)
    rng = random.Random(0)
    pid = book_pid(conn)

    def picks(scope, n):
        return {pick_section(conn, pid, scope, rng).section_path for _ in range(n)}

    # Prefix match on "source › path" wins, case-insensitive; "Ch3 › Ch1 recap" contains "ch1" but is not a prefix match.
    assert picks("book › ch1", 200) == {"Ch1 › Basics", "Ch1 › Gears"}
    # No prefix match: fall back to substring.
    assert picks("TUNING", 20) == {"Ch2 › Tuning"}
    # Empty scope = whole project.
    assert len(picks("", 400)) == 4


def test_pick_section_unknown_scope_returns_none(conn):
    add_section(conn, "Ch1 › Basics")
    assert pick_section(conn, book_pid(conn), "Nonexistent", random.Random(0)) is None


def test_pick_section_empty_book_returns_none(conn):
    assert pick_section(conn, book_pid(conn), None, random.Random(0)) is None


# --- projects scope search, mastery and picks ---


def add_chunk(conn, sid: int, key: str, path: str, text: str = "Invented filler text.", vec=VEC,
              url: str | None = None) -> None:
    page = None if url else 1
    conn.execute(
        "INSERT INTO chunks (source_id, section_key, url, node_path, section_path, chapter, page_start, page_end, "
        "text, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (sid, key, url, path, path, path.split(" › ")[0], page, page, text, vec),
    )


def test_search_stays_in_project(conn):
    p, q = db.create_project(conn, "P"), db.create_project(conn, "Q")
    sp, sq = db.upsert_source(conn, p, "SP", "pdf", "p.pdf"), db.upsert_source(conn, q, "SQ", "pdf", "q.pdf")
    add_chunk(conn, sp, "Ch1", "Ch1", "Invented gears turn.", unit(0))
    add_chunk(conn, sq, "Ch1", "Ch1", "Invented gears turn.", unit(0))
    assert search(conn, p, "gears", unit(0)) == [Hit("Ch1", "Ch1", 1, 1, "Invented gears turn.", "SP", None)]
    assert [h.source for h in search(conn, q, "gears", unit(0))] == ["SQ"]


def test_search_filters_by_source(conn):
    p = db.create_project(conn, "P")
    a, b = db.upsert_source(conn, p, "A", "pdf", "a.pdf"), db.upsert_source(conn, p, "B", "web", "b/")
    add_chunk(conn, a, "Ch1", "Ch1", "Invented gears turn.", unit(0))
    add_chunk(conn, b, "https://ex.test/g", "Gears", "Invented gears spin.", unit(1), url="https://ex.test/g")
    assert [h.source for h in search(conn, p, "gears", unit(0), source_id=b)] == ["B"]
    assert search(conn, p, "gears", unit(0), source_id=b)[0].url == "https://ex.test/g"


def test_same_title_two_sources_separate_mastery(conn):
    pid = db.create_project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", "a.pdf"), db.upsert_source(conn, pid, "B", "pdf", "b.pdf")
    add_chunk(conn, a, "Introduction", "Introduction")
    add_chunk(conn, b, "Introduction", "Introduction")
    record_attempt(conn, a, "Introduction", "Introduction", "Q?", "A.", 2, "ok")
    m = db.mastery(conn, pid)
    assert m[Section(a, "A", "Introduction", "Introduction")] == 2.0
    assert m[Section(b, "B", "Introduction", "Introduction")] is None


def test_renamed_lesson_keeps_attempts(conn):
    pid = db.create_project(conn, "P")
    s = db.upsert_source(conn, pid, "Web", "web", "data/web/web")
    url = "https://ex.test/x"
    add_chunk(conn, s, url, "Old", url=url)
    record_attempt(conn, s, url, "Old", "Q?", "A.", 1, "ok")
    conn.execute("DELETE FROM chunks WHERE source_id = %s", (s,))  # re-ingest: same url, new title
    add_chunk(conn, s, url, "New", url=url)
    assert db.mastery(conn, pid) == {Section(s, "Web", "https://ex.test/x", "New"): 1.0}


def test_mastery_ignores_other_projects(conn):
    p, q = db.create_project(conn, "P"), db.create_project(conn, "Q")
    add_chunk(conn, db.upsert_source(conn, q, "SQ", "pdf", "q.pdf"), "Ch1", "Ch1")
    assert db.mastery(conn, p) == {}
    assert pick_section(conn, p, None, random.Random(0)) is None


def test_pick_section_scope_matches_source_name(conn):
    pid = db.create_project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", "a.pdf"), db.upsert_source(conn, pid, "B", "pdf", "b.pdf")
    for sid in (a, b):
        add_chunk(conn, sid, "Ch1 › Basics", "Ch1 › Basics")
        add_chunk(conn, sid, "Ch2 › Tuning", "Ch2 › Tuning")
    rng = random.Random(0)
    assert {pick_section(conn, pid, "B", rng).source_id for _ in range(200)} == {b}
    assert {pick_section(conn, pid, "b › ch2", rng) for _ in range(50)} == {Section(b, "B", "Ch2 › Tuning", "Ch2 › Tuning")}
