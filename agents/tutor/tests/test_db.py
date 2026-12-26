import os
import random
import subprocess
import sys
import uuid

import psycopg
import pytest

from agents.tutor import db
from agents.tutor.db import Hit, Section, mastery, pick_section, record_attempt, search
from agents.tutor.store import rrf
from agents.tutor.tests.conftest import project, source_id, user
from agents.tutor.tests.test_chats import new_chat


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
    a, b = user(conn, "a@test"), user(conn, "b@test")
    pid = db.create_project(conn, "System design", a)
    assert db.project_id(conn, "System design", a) == pid
    assert db.project_id(conn, None, a) == pid  # only one project
    with pytest.raises(ValueError, match="no project named 'System design'; projects: none yet"):
        db.project_id(conn, "System design", b)  # someone else's
    db.create_project(conn, "Other", a)
    with pytest.raises(ValueError, match="System design"):
        db.project_id(conn, None, a)  # ambiguous: lists names
    with pytest.raises(ValueError, match="Other"):
        db.project_id(conn, "Nope", a)  # unknown: lists names
    db.create_project(conn, "Other", a)  # names may repeat
    with pytest.raises(ValueError, match="several projects named 'Other'"):
        db.project_id(conn, "Other", a)
    db.create_project(conn, "Other", b)
    assert db.list_projects(conn) == [("a@test", "Other", 0), ("a@test", "Other", 0), ("a@test", "System design", 0),
                                      ("b@test", "Other", 0)]


def test_templates_are_ownerless_and_listed_first(conn):
    tid = db.template_id(conn, "agentic-system-design", create=True)
    assert db.template_id(conn, "agentic-system-design", create=True) == tid
    with pytest.raises(ValueError, match="no template 'ai-engineering'"):
        db.template_id(conn, "ai-engineering")
    project(conn, "Mine")
    assert db.list_projects(conn) == [("template agentic-system-design", "Agentic system design", 0),
                                      ("a@test", "Mine", 0)]
    with pytest.raises(psycopg.errors.CheckViolation):  # only templates have no owner
        conn.execute("INSERT INTO projects (name) VALUES ('Nobody''s')")


def test_ids_are_uuids(conn):
    pid = project(conn, "P")
    assert isinstance(pid, uuid.UUID)
    assert isinstance(db.upsert_source(conn, pid, "Book", "pdf", "a.pdf"), uuid.UUID)


def test_project_id_none_with_no_projects(conn):
    with pytest.raises(ValueError):
        db.project_id(conn, None, user(conn))


def test_upsert_source_keeps_id(conn):
    pid = project(conn, "P")
    a = db.upsert_source(conn, pid, "Book", "pdf", "a.pdf")
    assert db.upsert_source(conn, pid, "Book", "pdf", "b.pdf") == a
    assert conn.execute("SELECT origin FROM sources WHERE id = %s", (a,)).fetchone()[0] == "b.pdf"
    assert db.list_projects(conn) == [("a@test", "P", 1)]


def test_source_names_unique_case_insensitively(conn):
    pid = project(conn, "P")
    a = db.upsert_source(conn, pid, "Hello Interview", "web", "a")
    assert db.upsert_source(conn, pid, "hello interview", "web", "b") == a
    assert conn.execute("SELECT name, origin FROM sources").fetchall() == [("Hello Interview", "b")]
    db.remove_source(conn, pid, "HELLO INTERVIEW")
    assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 0


def test_remove_source_cascades(conn):
    add(conn, "Ch1 › Basics", "Invented gears.", unit(0))  # files under project "Test", source "Book"
    pid, sid = project(conn), source_id(conn)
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
    return project(conn)


def by_path(m: dict) -> dict:
    return {s.section_path: v for s, v in m.items()}


# The search as it first was: two ranked legs in SQL, fused in Python. Kept here only to prove search_candidates
# plus Store.search return the same hits in the same order (ties within a leg broken by chunk id).
_FILTER = ("source_id IN (SELECT id FROM sources WHERE project_id = %(pid)s) "
           "AND (%(sid)s::uuid IS NULL OR source_id = %(sid)s) "
           "AND (%(prefix)s::text IS NULL OR section_path LIKE %(prefix)s || '%%')")
_LEGS = (f"SELECT id FROM chunks WHERE {_FILTER} ORDER BY embedding <=> %(vec)s::vector, id LIMIT %(n)s",
         f"SELECT id FROM chunks, websearch_to_tsquery('english', %(query)s) q WHERE tsv @@ q AND {_FILTER} "
         "ORDER BY ts_rank(tsv, q) DESC, id LIMIT %(n)s")


def legacy_search(conn, pid, query, vec, k=6, n=30, sid=None, prefix=None) -> list[Hit]:
    def esc(s):
        return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    params = {"pid": pid, "sid": sid, "query": query, "vec": str(vec), "n": n,
              "prefix": None if prefix is None else esc(prefix)}
    scores: dict = {}
    for sql in _LEGS:
        for rank, (id_,) in enumerate(conn.execute(sql, params).fetchall(), start=1):
            scores[id_] = scores.get(id_, 0.0) + 1 / (60 + rank)
    ids = sorted(scores, key=lambda i: -scores[i])[:k]
    rows = {r[0]: Hit(*r[1:]) for r in conn.execute(
        "SELECT c.id, node_path, section_path, page_start, page_end, text, s.name, url "
        "FROM chunks c JOIN sources s ON s.id = c.source_id WHERE c.id = ANY(%s)", (ids,))}
    return [rows[i] for i in ids]


def test_search_matches_the_python_fusion_it_started_as(conn):
    rng = random.Random(3)
    words = ["gears", "widgets", "LoRA", "adapters", "tuning", "frozen", "cheap", "model", "spin", "turn"]
    for i in range(60):
        vec = [rng.random() for _ in range(DIM)]
        chapter = f"Ch{i % 7}{'_x' if i % 11 == 0 else ''}"
        add(conn, f"{chapter} › S{i}", " ".join(rng.sample(words, 4)), vec, page=i)
    pid, found = book_pid(conn), 0
    for _ in range(12):
        vec = [rng.random() for _ in range(DIM)]
        query, k, n = rng.choice(words + ["the", "nothing matches"]), rng.choice([1, 6, 20]), rng.choice([5, 30])
        prefix = rng.choice([None, "Ch1", "Ch0_", "Ch3 ›"])
        hits = search(conn, pid, query, vec, k=k, n=n, section_prefix=prefix)
        assert hits == legacy_search(conn, pid, query, vec, k=k, n=n, prefix=prefix), (query, k, n, prefix)
        found += len(hits)
    assert found > 30


FUNCTIONS = ("catalog", "search_candidates", "mastery", "quiz_material", "section_ref", "record_attempt", "claim_chat",
             "release_chat", "append_history", "begin_turn", "finish_turn",
             "learn_context", "save_learn_turn", "restart_learn")  # the last three: Learn (step 4)
BROWSER_FUNCTIONS = ("delete_my_account", "ensure_starter_projects", "hide_source", "my_usage",
                     "restore_starter_sources", "start_from_template",
                     "learn_chapters", "start_learn_session")  # take the user from the JWT; the last two: Learn
INTERNAL_FUNCTIONS = ("allowance", "allowed_templates", "capacity_paused", "copy_template", "limit_value",
                      "touch_activity", "use_allowance", "user_plan",  # called only by the functions above
                      "capacity_usage", "cleanup_accounts", "cleanup_files", "fail_stuck_sources")  # tutor-cleanup
# Step 5: uploads (source_from_browser is the sources trigger).
FUNCTIONS += ("claim_source", "commit_source_index", "fail_source", "reserve_source_bytes", "set_starter_prompts",
              "stage_source_chunks")
BROWSER_FUNCTIONS += ("create_project",)
FUNCTIONS += ("record_snapshot",)  # step 6: links
INTERNAL_FUNCTIONS += ("can_add_source", "expire_pending", "leased_source", "mb_left", "source_from_browser",
                       "source_deleted")
BEGIN = "SELECT tutor.begin_turn(gen_random_uuid(), NULL, '{}')"


def test_only_tutor_agent_may_execute_the_functions(conn):
    rows = conn.execute(
        "SELECT p.proname, has_function_privilege('anon', p.oid, 'EXECUTE'), "
        "has_function_privilege('authenticated', p.oid, 'EXECUTE'), "
        "has_function_privilege('tutor_agent', p.oid, 'EXECUTE'), p.prosecdef "
        "FROM pg_proc p WHERE p.pronamespace = 'tutor'::regnamespace ORDER BY 1").fetchall()
    assert rows == sorted([(name, False, False, True, True) for name in FUNCTIONS]
                          + [(name, False, True, False, True) for name in BROWSER_FUNCTIONS]
                          + [("join_waitlist", True, False, False, True)]  # signed-out visitors' only one
                          + [(name, False, False, False, True) for name in INTERNAL_FUNCTIONS])
    for role in ("anon", "authenticated"):
        with conn.transaction(force_rollback=True), pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(f"SET LOCAL ROLE {role}")
            conn.execute(BEGIN)


def test_tutor_agent_can_execute_but_not_read_tables(conn):
    with conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL ROLE tutor_agent")
        assert conn.execute(BEGIN).fetchone()[0]["today"] == 1
    for table in ("chats", "attempts", "chunks", "sources", "projects", "activity_log", "waitlist"):
        with conn.transaction(force_rollback=True), pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SET LOCAL ROLE tutor_agent")
            conn.execute(f"SELECT 1 FROM tutor.{table}")
    assert conn.execute("SELECT pg_has_role('authenticator', 'tutor_agent', 'MEMBER')").fetchone() == (True,)


def test_migrate_is_idempotent(conn):
    db.migrate(conn)
    test_only_tutor_agent_may_execute_the_functions(conn)


def test_rrf_prefers_items_in_both_lists_and_ties_keep_first_appearance():
    assert rrf([["a", "b"], ["c", "b"]]) == ["b", "a", "c"]  # a and c tie at 1/61: a (vector leg) came first
    assert rrf([[], []]) == []


def test_search_candidates_are_both_ranked_legs(conn):
    add(conn, "Ch1 › Basics", "Gears turn widgets.", unit(0))
    add(conn, "Ch2 › Tuning", "LoRA adapters.", unit(1))
    rows = conn.execute("SELECT leg, rnk, section_path FROM tutor.search_candidates(project => %s, query => 'gears', "
                        "vec => %s, n => 5) ORDER BY leg, rnk", (book_pid(conn), str(unit(1)))).fetchall()
    assert rows == [(1, 1, "Ch2 › Tuning"), (1, 2, "Ch1 › Basics"), (2, 1, "Ch1 › Basics")]


def test_search_legs_are_top_n_sorts_of_narrow_rows(conn):
    # On 5,000 chunks, a window over every wide row, or a text `vec` cast per row, made it ~15x slower (report).
    body, args = conn.execute("SELECT prosrc, pg_get_function_arguments(oid) FROM pg_proc "
                              "WHERE proname = 'search_candidates'").fetchone()
    assert body.count("LIMIT n") == 2 and "c.*" not in body and "::vector" not in body
    assert "vec vector" in args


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
    p, q = project(conn, "P"), project(conn, "Q")
    sp, sq = db.upsert_source(conn, p, "SP", "pdf", "p.pdf"), db.upsert_source(conn, q, "SQ", "pdf", "q.pdf")
    add_chunk(conn, sp, "Ch1", "Ch1", "Invented gears turn.", unit(0))
    add_chunk(conn, sq, "Ch1", "Ch1", "Invented gears turn.", unit(0))
    assert search(conn, p, "gears", unit(0)) == [Hit("Ch1", "Ch1", 1, 1, "Invented gears turn.", "SP", None)]
    assert [h.source for h in search(conn, q, "gears", unit(0))] == ["SQ"]


def test_search_filters_by_source(conn):
    p = project(conn, "P")
    a, b = db.upsert_source(conn, p, "A", "pdf", "a.pdf"), db.upsert_source(conn, p, "B", "web", "b/")
    add_chunk(conn, a, "Ch1", "Ch1", "Invented gears turn.", unit(0))
    add_chunk(conn, b, "https://ex.test/g", "Gears", "Invented gears spin.", unit(1), url="https://ex.test/g")
    assert [h.source for h in search(conn, p, "gears", unit(0), source_ids=[b])] == ["B"]
    assert search(conn, p, "gears", unit(0), source_ids=[b])[0].url == "https://ex.test/g"
    assert {h.source for h in search(conn, p, "gears", unit(0), source_ids=[a, b])} == {"A", "B"}
    assert search(conn, p, "gears", unit(0), source_ids=[]) == []


def test_same_title_two_sources_separate_mastery(conn):
    pid = project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", "a.pdf"), db.upsert_source(conn, pid, "B", "pdf", "b.pdf")
    add_chunk(conn, a, "Introduction", "Introduction")
    add_chunk(conn, b, "Introduction", "Introduction")
    record_attempt(conn, user(conn), None, a, "Introduction", "Introduction", "Q?", "A.", 2, "ok")
    m = db.mastery(conn, pid, user(conn))
    assert m[Section(a, "A", "Introduction", "Introduction")] == 2.0
    assert m[Section(b, "B", "Introduction", "Introduction")] is None


def test_renamed_lesson_keeps_attempts(conn):
    pid = project(conn, "P")
    s = db.upsert_source(conn, pid, "Web", "web", "data/web/web")
    url = "https://ex.test/x"
    add_chunk(conn, s, url, "Old", url=url)
    record_attempt(conn, user(conn), None, s, url, "Old", "Q?", "A.", 1, "ok")
    conn.execute("DELETE FROM chunks WHERE source_id = %s", (s,))  # re-ingest: same url, new title
    add_chunk(conn, s, url, "New", url=url)
    assert db.mastery(conn, pid, user(conn)) == {Section(s, "Web", "https://ex.test/x", "New"): 1.0}


def test_mastery_ignores_other_projects(conn):
    p, q = project(conn, "P"), project(conn, "Q")
    add_chunk(conn, db.upsert_source(conn, q, "SQ", "pdf", "q.pdf"), "Ch1", "Ch1")
    assert db.mastery(conn, p, user(conn)) == {}
    assert pick_section(conn, p, user(conn), None, random.Random(0)) is None


def test_pick_section_scope_matches_source_name(conn):
    pid = project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", "a.pdf"), db.upsert_source(conn, pid, "B", "pdf", "b.pdf")
    for sid in (a, b):
        add_chunk(conn, sid, "Ch1 › Basics", "Ch1 › Basics")
        add_chunk(conn, sid, "Ch2 › Tuning", "Ch2 › Tuning")
    rng = random.Random(0)
    assert {pick_section(conn, pid, user(conn), "B", rng).source_id for _ in range(200)} == {b}
    assert {pick_section(conn, pid, user(conn), "b › ch2", rng) for _ in range(50)} == {Section(b, "B", "Ch2 › Tuning", "Ch2 › Tuning")}


def test_chunk_position_is_unique_per_source_version(conn):
    rows = conn.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'chunks_source_ver_ord'").fetchall()
    assert rows and "UNIQUE" in rows[0][0] and "(source_id, version, ord)" in rows[0][0]
    assert conn.execute("SELECT to_regclass('tutor.chunks_source_ord')").fetchone() == (None,)


# --- per user ---


def test_mastery_is_per_user(conn):
    add_section(conn, "Ch1 › Basics")
    a, b = user(conn, "a@test"), user(conn, "b@test")
    record_attempt(conn, a, None, source_id(conn), "Ch1 › Basics", "Ch1 › Basics", "Q?", "A.", 2, "ok")
    assert by_path(mastery(conn, book_pid(conn), a)) == {"Ch1 › Basics": 2.0}
    assert mastery(conn, book_pid(conn), b) == {}  # not b's project: nothing (§4.3 owner check)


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


def test_migrate_drops_functions_made_by_hand(conn):
    # functions.sql owns the schema's functions: one made by hand (or left by a retired step) is gone after migrate,
    # so it can't keep PUBLIC's default EXECUTE
    conn.execute("CREATE FUNCTION tutor.by_hand() RETURNS int LANGUAGE sql AS 'SELECT 1'")
    db.migrate(conn)
    assert conn.execute("SELECT to_regprocedure('tutor.by_hand()')").fetchone() == (None,)


def test_no_parameter_shares_a_name_with_a_column(conn):
    # in a SQL function a column silently wins over a parameter of the same name; record_attempt qualifies its three,
    # start_learn_session (plpgsql) copies `chapter` into a variable first
    shared = conn.execute(
        "SELECT p.proname, a FROM pg_proc p, unnest(p.proargnames[1:p.pronargs]) a "  # inputs only, not RETURNS TABLE
        "WHERE p.pronamespace = 'tutor'::regnamespace AND a IN "
        "(SELECT column_name FROM information_schema.columns WHERE table_schema = 'tutor') ORDER BY 1, 2").fetchall()
    assert shared == [("record_attempt", "feedback"), ("record_attempt", "question"), ("record_attempt", "score"),
                      ("start_learn_session", "chapter")]


def test_functions_pin_pg_temp_last(conn):
    configs = conn.execute("SELECT proname, proconfig FROM pg_proc WHERE pronamespace = 'tutor'::regnamespace"
                           ).fetchall()
    assert configs and all("search_path=tutor, extensions, public, pg_temp" in (c or []) for _, c in configs), configs


def test_finish_turn_settles_only_a_pending_turn(conn):
    # so a leaked agent token can't relabel today's counted turns as 'limit' and switch the cap off
    begun = conn.execute(BEGIN).fetchone()[0]
    assert conn.execute(BEGIN).fetchone()[0]["today"] == 2
    conn.execute("SELECT tutor.finish_turn(%s, 'ok', '{\"mode\": \"answer\"}')", (begun["id"],))
    conn.execute("SELECT tutor.finish_turn(%s, 'limit', '{}')", (begun["id"],))
    assert conn.execute("SELECT outcome, meta FROM activity_log WHERE id = %s", (begun["id"],)).fetchone() == (
        "ok", {"mode": "answer"})


def test_daily_count_skips_limit_and_end_quiz_rows_and_other_days(conn):
    conn.execute("INSERT INTO activity_log (user_id, kind, outcome, meta, created_at) VALUES "
                 "(gen_random_uuid(), 'turn', 'limit', '{}', now()), "
                 "(gen_random_uuid(), 'turn', 'ok', '{\"button\": \"end_quiz\"}', now()), "
                 "(gen_random_uuid(), 'visit', 'ok', '{}', now()), "
                 "(gen_random_uuid(), 'turn', 'ok', '{}', date_trunc('day', now(), 'UTC') - interval '1 second'), "
                 "(gen_random_uuid(), 'turn', 'failed', '{}', now())")
    assert conn.execute(BEGIN).fetchone()[0]["today"] == 2  # the failed one and this one


def test_migrate_upgrades_a_database_with_the_usage_table(conn):
    chat = new_chat(conn, user(conn))
    conn.execute("DROP TABLE activity_log")
    conn.execute("DROP POLICY chats_insert ON chats")  # the old one didn't check turn_state
    conn.execute("ALTER TABLE chats DROP COLUMN turn_state")
    conn.execute("CREATE TABLE usage (day date PRIMARY KEY, turns int NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO usage VALUES (current_date, 5)")
    db.migrate(conn)
    db.migrate(conn)  # and again: idempotent
    assert conn.execute("SELECT to_regclass('tutor.usage')").fetchone() == (None,)
    assert conn.execute("SELECT turn_state FROM chats WHERE id = %s", (chat,)).fetchone() == ({},)
    assert conn.execute(BEGIN).fetchone()[0]["today"] == 1
    test_only_tutor_agent_may_execute_the_functions(conn)


def test_no_function_returns_an_unbounded_set(conn):
    # hosted PostgREST cuts set-returning RPCs at max_rows (1000); search_candidates is capped at 2n, section_ref by
    # LIMIT 1
    sets = {r[0] for r in conn.execute("SELECT proname FROM pg_proc WHERE pronamespace = 'tutor'::regnamespace "
                                       "AND proretset")}
    assert sets <= {"search_candidates", "section_ref"}


def test_tutor_agent_can_use_the_vector_type(conn):
    """PostgREST casts search_candidates' `vec` as tutor_agent; on Supabase the type lives in `extensions`."""
    assert conn.execute("SELECT has_schema_privilege('tutor_agent', t.typnamespace, 'USAGE') FROM pg_type t "
                        "WHERE t.typname = 'vector'").fetchone()[0]
