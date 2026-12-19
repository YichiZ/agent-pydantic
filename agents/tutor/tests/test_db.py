import os
import random
import subprocess
import sys
import uuid

import psycopg
import pytest

from agents.tutor import db
from agents.tutor.db import Hit, Section, mastery, pick_section, record_attempt, rrf, search
from agents.tutor.tests.conftest import source_id, user


def test_init_db_creates_tables(conn):
    db.init_db(conn)  # idempotent on top of the fixture's reset
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO attempts (user_id, source_id, section_key, section_path, question, user_answer, score, feedback) "
            "VALUES (%s, %s, '1', '1', 'q', 'a', 3, 'f')", (user(conn), source_id(conn)))


def test_tables_live_in_tutor_schema(conn):
    rows = conn.execute("SELECT table_schema FROM information_schema.tables WHERE table_name = 'chunks'").fetchall()
    assert rows == [("tutor",)]


def test_connect_sets_search_path(conn):
    # SET after connecting, so a pooler that drops startup options still lands tables in `tutor`
    assert conn.execute("SHOW search_path").fetchone()[0] == "tutor, extensions, public"


def test_connect_without_url_fails_clearly(monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", None)
    with pytest.raises(db.MissingDatabaseURL, match="DATABASE_URL is not set"):
        db.connect()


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


def test_ids_are_uuids(conn):
    pid = db.create_project(conn, "P")
    assert isinstance(pid, uuid.UUID)
    assert isinstance(db.upsert_source(conn, pid, "Book", "pdf", "a.pdf"), uuid.UUID)


def test_project_id_none_with_no_projects(conn):
    with pytest.raises(ValueError):
        db.project_id(conn, None)


def test_upsert_source_keeps_id(conn):
    pid = db.create_project(conn, "P")
    a = db.upsert_source(conn, pid, "Book", "pdf", "a.pdf")
    assert db.upsert_source(conn, pid, "Book", "pdf", "b.pdf") == a
    assert conn.execute("SELECT origin FROM sources WHERE id = %s", (a,)).fetchone()[0] == "b.pdf"
    assert db.list_projects(conn) == [("P", 1)]


def test_source_names_unique_case_insensitively(conn):
    pid = db.create_project(conn, "P")
    a = db.upsert_source(conn, pid, "Hello Interview", "web", "a")
    assert db.upsert_source(conn, pid, "hello interview", "web", "b") == a
    assert conn.execute("SELECT name, origin FROM sources").fetchall() == [("Hello Interview", "b")]
    db.remove_source(conn, pid, "HELLO INTERVIEW")
    assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 0


def test_remove_source_cascades(conn):
    add(conn, "Ch1 › Basics", "Invented gears.", unit(0))  # files under project "Test", source "Book"
    pid, sid = db.project_id(conn, "Test"), source_id(conn)
    record_attempt(conn, user(conn), None, sid, "Ch1 › Basics", "Ch1 › Basics", "Q?", "A.", 1, "ok")
    assert conn.execute("SELECT count(*) FROM attempts WHERE source_id = %s", (sid,)).fetchone()[0] == 1
    db.remove_source(conn, pid, "Book")
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
    with pytest.raises(ValueError):
        db.remove_source(conn, pid, "Book")


# --- search ---


DIM = 1536


def unit(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def add(conn, section_path: str, text: str, vec: list[float], page: int = 1) -> None:
    conn.execute(
        "INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, page_start, page_end, text, "
        "embedding) VALUES (%s, (SELECT count(*) FROM chunks WHERE source_id = %s), %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (source_id(conn), source_id(conn), section_path, section_path, section_path, section_path.split(" › ")[0], page, page, text, vec),
    )


def book_pid(conn) -> uuid.UUID:
    """Project "Test", which holds source "Book"."""
    source_id(conn)
    return db.project_id(conn, "Test")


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
        "INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, page_start, page_end, text, "
        "embedding) VALUES (%s, (SELECT count(*) FROM chunks WHERE source_id = %s), %s, %s, %s, %s, 1, 1, 'Invented filler text.', %s::vector)",
        (source_id(conn), source_id(conn), section_path, section_path, section_path, section_path.split(" › ")[0], VEC),
    )


def attempt(conn, section_path: str, score: int) -> None:
    record_attempt(conn, user(conn), None, source_id(conn), section_path, section_path, "Q?", "A.", score, "ok")


def test_mastery_last_three_only(conn):
    add_section(conn, "Ch1 › Basics")
    for s in (0, 0, 2, 2, 1):  # oldest first; last three are 2, 2, 1
        attempt(conn, "Ch1 › Basics", s)
    assert by_path(mastery(conn, book_pid(conn), user(conn))) == {"Ch1 › Basics": pytest.approx(5 / 3)}


def test_unseen_is_none(conn):
    add_section(conn, "Ch1 › Basics")
    add_section(conn, "Ch2 › Tuning")
    attempt(conn, "Ch1 › Basics", 2)
    assert by_path(mastery(conn, book_pid(conn), user(conn))) == {"Ch1 › Basics": 2.0, "Ch2 › Tuning": None}


def test_orphan_attempts_hidden(conn):
    add_section(conn, "Ch1 › Basics")
    conn.execute("INSERT INTO attempts (user_id, source_id, section_key, section_path, question, user_answer, score, "
                 "feedback) VALUES (%s, %s, 'Gone › Old', 'Gone › Old', 'Q?', 'A.', 0, 'ok')", (user(conn), source_id(conn)))
    assert by_path(mastery(conn, book_pid(conn), user(conn))) == {"Ch1 › Basics": None}
    assert pick_section(conn, book_pid(conn), user(conn), "Gone", random.Random(0)) is None


def test_pick_section_favours_weak(conn):
    add_section(conn, "Ch1 › Weak")
    add_section(conn, "Ch2 › Strong")
    attempt(conn, "Ch1 › Weak", 0)
    for _ in range(3):
        attempt(conn, "Ch2 › Strong", 2)
    rng = random.Random(42)
    picks = [pick_section(conn, book_pid(conn), user(conn), None, rng).section_path for _ in range(1000)]
    assert picks.count("Ch1 › Weak") > 700


def test_pick_section_respects_scope(conn):
    for p in ("Ch1 › Basics", "Ch1 › Gears", "Ch2 › Tuning", "Ch3 › Ch1 recap"):
        add_section(conn, p)
    rng = random.Random(0)
    pid = book_pid(conn)

    def picks(scope, n):
        return {pick_section(conn, pid, user(conn), scope, rng).section_path for _ in range(n)}

    # Prefix match on "source › path" wins, case-insensitive; "Ch3 › Ch1 recap" contains "ch1" but is not a prefix match.
    assert picks("book › ch1", 200) == {"Ch1 › Basics", "Ch1 › Gears"}
    # No prefix match: fall back to substring.
    assert picks("TUNING", 20) == {"Ch2 › Tuning"}
    # Empty scope = whole project.
    assert len(picks("", 400)) == 4


def test_pick_section_unknown_scope_returns_none(conn):
    add_section(conn, "Ch1 › Basics")
    assert pick_section(conn, book_pid(conn), user(conn), "Nonexistent", random.Random(0)) is None


def test_pick_section_empty_book_returns_none(conn):
    assert pick_section(conn, book_pid(conn), user(conn), None, random.Random(0)) is None


# --- projects scope search, mastery and picks ---


def add_chunk(conn, sid: uuid.UUID, key: str, path: str, text: str = "Invented filler text.", vec=VEC,
              url: str | None = None) -> None:
    page = None if url else 1
    conn.execute(
        "INSERT INTO chunks (source_id, ord, section_key, url, node_path, section_path, chapter, page_start, page_end, "
        "text, embedding) VALUES (%s, (SELECT count(*) FROM chunks WHERE source_id = %s), %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (sid, sid, key, url, path, path, path.split(" › ")[0], page, page, text, vec),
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
    record_attempt(conn, user(conn), None, a, "Introduction", "Introduction", "Q?", "A.", 2, "ok")
    m = db.mastery(conn, pid, user(conn))
    assert m[Section(a, "A", "Introduction", "Introduction")] == 2.0
    assert m[Section(b, "B", "Introduction", "Introduction")] is None


def test_renamed_lesson_keeps_attempts(conn):
    pid = db.create_project(conn, "P")
    s = db.upsert_source(conn, pid, "Web", "web", "data/web/web")
    url = "https://ex.test/x"
    add_chunk(conn, s, url, "Old", url=url)
    record_attempt(conn, user(conn), None, s, url, "Old", "Q?", "A.", 1, "ok")
    conn.execute("DELETE FROM chunks WHERE source_id = %s", (s,))  # re-ingest: same url, new title
    add_chunk(conn, s, url, "New", url=url)
    assert db.mastery(conn, pid, user(conn)) == {Section(s, "Web", "https://ex.test/x", "New"): 1.0}


def test_mastery_ignores_other_projects(conn):
    p, q = db.create_project(conn, "P"), db.create_project(conn, "Q")
    add_chunk(conn, db.upsert_source(conn, q, "SQ", "pdf", "q.pdf"), "Ch1", "Ch1")
    assert db.mastery(conn, p, user(conn)) == {}
    assert pick_section(conn, p, user(conn), None, random.Random(0)) is None


def test_pick_section_scope_matches_source_name(conn):
    pid = db.create_project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", "a.pdf"), db.upsert_source(conn, pid, "B", "pdf", "b.pdf")
    for sid in (a, b):
        add_chunk(conn, sid, "Ch1 › Basics", "Ch1 › Basics")
        add_chunk(conn, sid, "Ch2 › Tuning", "Ch2 › Tuning")
    rng = random.Random(0)
    assert {pick_section(conn, pid, user(conn), "B", rng).source_id for _ in range(200)} == {b}
    assert {pick_section(conn, pid, user(conn), "b › ch2", rng) for _ in range(50)} == {Section(b, "B", "Ch2 › Tuning", "Ch2 › Tuning")}


def test_chunk_position_is_unique_per_source(conn):
    rows = conn.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'chunks_source_ord'").fetchall()
    assert rows and "UNIQUE" in rows[0][0] and "(source_id, ord)" in rows[0][0]


# --- per user ---


def test_mastery_is_per_user(conn):
    add_section(conn, "Ch1 › Basics")
    a, b = user(conn, "a@test"), user(conn, "b@test")
    record_attempt(conn, a, None, source_id(conn), "Ch1 › Basics", "Ch1 › Basics", "Q?", "A.", 2, "ok")
    assert by_path(mastery(conn, book_pid(conn), a)) == {"Ch1 › Basics": 2.0}
    assert by_path(mastery(conn, book_pid(conn), b)) == {"Ch1 › Basics": None}


def test_pick_section_ignores_other_users(conn):
    for p in ("Ch1 › A", "Ch2 › B", "Ch3 › C"):
        add_section(conn, p)
    a, b = user(conn, "a@test"), user(conn, "b@test")
    before = [pick_section(conn, book_pid(conn), a, None, random.Random(7)) for _ in range(20)]
    for p in ("Ch1 › A", "Ch2 › B"):
        for _ in range(3):
            record_attempt(conn, b, None, source_id(conn), p, p, "Q?", "A.", 2, "ok")
    assert [pick_section(conn, book_pid(conn), a, None, random.Random(7)) for _ in range(20)] == before


def test_user_id_for(conn):
    a = user(conn, "a@test")
    assert db.user_id_for(conn, "a@test") == a
    with pytest.raises(ValueError, match="no user nobody@test"):
        db.user_id_for(conn, "nobody@test")


def test_chat_model_from_env():
    code = "from agents.tutor import db; print(db.CHAT_MODEL)"
    env = {**os.environ, "TUTOR_CHAT_MODEL": "openai:x"}
    assert subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                          check=True).stdout.strip() == "openai:x"
    env.pop("TUTOR_CHAT_MODEL")
    assert subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                          check=True).stdout.strip() == "openai-codex:gpt-6.1-terra"


def test_init_db_does_not_wait_on_a_live_turn(conn):
    # every CLI command runs init_db; a turn holds its chat row from load to save, so init_db must take no table lock
    from agents.tutor.tests.conftest import TEST_URL

    source_id(conn)
    chat = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, (SELECT id FROM projects), 't') "
                        "RETURNING id", (user(conn),)).fetchone()[0]
    turn = db.connect(TEST_URL)
    with turn.transaction():
        turn.execute("SELECT * FROM chats WHERE id = %s FOR UPDATE", (chat,))
        turn.execute("UPDATE chats SET history = '[]' WHERE id = %s", (chat,))
        conn.execute("SET lock_timeout = '1s'")
        db.init_db(conn)
    turn.close()


def test_migrate_fails_fast_behind_a_live_turn(conn, monkeypatch):
    from agents.tutor.tests.conftest import TEST_URL

    monkeypatch.setattr(db, "LOCK_TIMEOUT", "100ms")
    turn = db.connect(TEST_URL)
    with turn.transaction():
        turn.execute("SELECT * FROM chats FOR UPDATE")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            db.migrate(conn)
    turn.close()
