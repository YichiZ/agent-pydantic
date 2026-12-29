"""The new shell's backend (step 3): passage counts, hiding and restoring starter rows, Start from …, the monthly
message allowance, my_usage, starter prompts and legacy users."""

import asyncio
import datetime
import threading
import uuid
from pathlib import Path

import psycopg
import pytest

from agents.tutor import db, ingest
from agents.tutor.tests.conftest import TEST_URL, project, user
from agents.tutor.tests.test_projects import AIE, ASD, as_user, ensure, old_database, templates

ASD_PROMPTS = ["Walk me through the delivery framework", "How should an agent recover from a failing tool?"]
AIE_PROMPTS = ["When should I fine-tune instead of prompting?", "How do I evaluate open-ended model outputs?"]
MiB = 1024 * 1024


def call(conn, uid: uuid.UUID | None, sql: str, args=()):
    """One statement as the signed-in user, in its own transaction; its single value."""
    with conn.transaction():
        as_user(conn, uid)
        return conn.execute(sql, args).fetchone()[0]


def starter_rows(conn, uid: uuid.UUID) -> dict[str, tuple]:
    """name -> (id, hidden) of the user's starter rows."""
    return {n: (i, h) for i, n, h in conn.execute(
        "SELECT s.id, s.name, s.hidden_at IS NOT NULL FROM sources s JOIN projects p ON p.id = s.project_id "
        "WHERE p.user_id = %s AND s.template_source_id IS NOT NULL", (uid,))}


def resets_on() -> str:
    today = datetime.datetime.now(datetime.UTC).date()
    return (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1).isoformat()


# --- meta.passages ---


def test_copies_know_their_passage_count(conn):
    templates(conn)
    ensure(conn, uid := user(conn))
    assert {n: m["passages"] for n, m in conn.execute(
        "SELECT s.name, s.meta FROM sources s JOIN projects p ON p.id = s.project_id WHERE p.user_id = %s",
        (uid,))} == {"Introduction": 2, "RAG": 2}
    assert conn.execute("SELECT meta->>'collection', meta->'sort_order' FROM sources s JOIN projects p "
                        "ON p.id = s.project_id WHERE p.user_id = %s AND s.name = 'RAG'", (uid,)).fetchone() == (
        "Hello Interview", 2)


def test_ingest_writes_the_passage_count(conn, monkeypatch):
    from agents.tutor.tests.test_ingest import ENTRIES, PAGES, fake_embed

    monkeypatch.setattr(ingest, "read_pdf", lambda path: (PAGES, ENTRIES))
    sid = db.upsert_source(conn, project(conn), "Book", "pdf", "book.pdf")
    conn.execute("UPDATE sources SET meta = '{\"collection\": \"C\"}' WHERE id = %s", (sid,))
    n = asyncio.run(ingest.ingest(conn, sid, Path("book.pdf"), embed=fake_embed))
    assert conn.execute("SELECT meta FROM sources WHERE id = %s", (sid,)).fetchone() == ({"collection": "C",
                                                                                            "passages": n},)


def test_migrate_backfills_passage_counts(conn):
    tpl = templates(conn)
    ensure(conn, user(conn))
    conn.execute("UPDATE sources SET meta = meta - 'passages'")
    db.migrate(conn)
    counts = dict(conn.execute("SELECT s.name || coalesce(' ' || p.template_slug, ''), (s.meta->>'passages')::int "
                               "FROM sources s JOIN projects p ON p.id = s.project_id"))
    assert counts == {"Introduction agentic-system-design": 2, "RAG agentic-system-design": 2,
                      "Retired agentic-system-design": 2, "AI Engineering ai-engineering": 1,
                      "Introduction": 2, "RAG": 2}
    assert conn.execute("SELECT meta->>'collection' FROM sources WHERE project_id = %s AND name = 'RAG'",
                        (tpl[ASD],)).fetchone() == ("Hello Interview",)


# --- starter prompts and legacy users (migration) ---


def test_migrate_sets_starter_prompts_where_there_are_none(conn):
    tpl = templates(conn)  # ASD already has its own prompt; AIE has none
    ensure(conn, uid := user(conn))
    conn.execute("INSERT INTO projects (user_id, name, template_id) VALUES (%s, 'AI engineering', %s)", (uid, tpl[AIE]))
    db.migrate(conn)
    assert dict(conn.execute("SELECT template_slug, starter_prompts FROM projects WHERE user_id IS NULL")) == {
        ASD: ["What is RAG?"], AIE: AIE_PROMPTS}
    assert dict(conn.execute("SELECT name, starter_prompts FROM projects WHERE user_id = %s", (uid,))) == {
        "Agentic system design": ["What is RAG?"], "AI engineering": AIE_PROMPTS}


def test_migrate_gives_templates_their_prompts(conn):
    old = old_database(conn)
    db.migrate(conn)
    assert dict(conn.execute("SELECT coalesce(t.template_slug, p.template_slug), p.starter_prompts FROM projects p "
                             "LEFT JOIN projects t ON t.id = p.template_id")) == {ASD: ASD_PROMPTS, AIE: AIE_PROMPTS}
    assert conn.execute("SELECT count(*) FROM projects").fetchone() == (2 + 2 * len(old["users"]),)


def test_users_migrated_in_step_2_are_legacy(conn):
    old = old_database(conn)
    db.migrate(conn)
    later = user(conn, "new@test")
    ensure(conn, later)
    db.migrate(conn)  # again: one row each
    legacy = sorted(r[0] for r in conn.execute("SELECT user_id FROM activity_log WHERE kind = 'legacy'"))
    assert legacy == sorted(old["users"].values())
    assert call(conn, later, "SELECT tutor.my_usage()")["templates"] == [ASD]
    assert call(conn, old["users"]["a@test"], "SELECT tutor.my_usage()")["templates"] == [ASD, AIE]


# --- hide and restore ---


def test_hide_and_restore_starter_rows_keep_quiz_history(conn):
    templates(conn)
    ensure(conn, uid := user(conn))
    rows = starter_rows(conn, uid)
    pid = conn.execute("SELECT id FROM projects WHERE user_id = %s", (uid,)).fetchone()[0]
    db.record_attempt(conn, uid, None, rows["RAG"][0], "k", "RAG", "Q?", "A.", 1, "f")
    for name in ("RAG", "Introduction"):
        call(conn, uid, "SELECT tutor.hide_source(%s)::text", (rows[name][0],))
    assert {n: h for n, (_, h) in starter_rows(conn, uid).items()} == {"RAG": True, "Introduction": True}
    assert db.local(conn).catalog(pid).sources == {}
    assert call(conn, uid, "SELECT tutor.restore_starter_sources(%s)", (pid,)) == 2
    assert call(conn, uid, "SELECT tutor.restore_starter_sources(%s)", (pid,)) == 0
    assert {n: h for n, (_, h) in starter_rows(conn, uid).items()} == {"RAG": False, "Introduction": False}
    assert conn.execute("SELECT count(*) FROM attempts WHERE source_id = %s", (rows["RAG"][0],)).fetchone() == (1,)


def test_only_own_starter_rows_can_be_hidden(conn):
    tpl = templates(conn)
    a, b = user(conn, "a@test"), user(conn, "b@test")
    ensure(conn, a)
    ensure(conn, b)
    own = db.upsert_source(conn, project(conn, "Mine", "b@test"), "Upload", "pdf", "u.pdf")
    template_row = conn.execute("SELECT id FROM sources WHERE project_id = %s LIMIT 1", (tpl[ASD],)).fetchone()[0]
    for sid in (starter_rows(conn, a)["RAG"][0], own, template_row, uuid.uuid4()):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="starter"):
            call(conn, b, "SELECT tutor.hide_source(%s)::text", (sid,))
    assert conn.execute("SELECT count(*) FROM sources WHERE hidden_at IS NOT NULL").fetchone() == (1,)  # "Retired"
    a_project = conn.execute("SELECT id FROM projects WHERE user_id = %s", (a,)).fetchone()[0]
    conn.execute("UPDATE sources SET hidden_at = now() WHERE project_id = %s", (a_project,))
    assert call(conn, b, "SELECT tutor.restore_starter_sources(%s)", (a_project,)) == 0
    assert conn.execute("SELECT count(*) FROM sources WHERE project_id = %s AND hidden_at IS NULL",
                        (a_project,)).fetchone() == (0,)


# --- Start from … ---


def test_start_from_template_copies_once(conn):
    templates(conn)
    uid = user(conn)
    pid = call(conn, uid, "SELECT tutor.start_from_template(%s)", (ASD,))
    assert conn.execute("SELECT user_id, name FROM projects WHERE id = %s", (pid,)).fetchone() == (
        uid, "Agentic system design")
    assert call(conn, uid, "SELECT tutor.start_from_template(%s)", (ASD,)) == pid  # at most one copy
    assert conn.execute("SELECT count(*) FROM projects WHERE user_id = %s", (uid,)).fetchone() == (1,)
    assert call(conn, uid, "SELECT tutor.my_usage()")["projects"]["used"] == 0  # no allowance used
    conn.execute("DELETE FROM projects WHERE id = %s", (pid,))
    assert call(conn, uid, "SELECT tutor.start_from_template(%s)", (ASD,)) != pid  # re-added after a delete


def test_ai_engineering_is_for_legacy_users_only(conn):
    templates(conn)
    uid = user(conn)
    for slug in (AIE, "nope"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            call(conn, uid, "SELECT tutor.start_from_template(%s)", (slug,))
    conn.execute("INSERT INTO activity_log (user_id, kind) VALUES (%s, 'legacy')", (uid,))
    pid = call(conn, uid, "SELECT tutor.start_from_template(%s)", (AIE,))
    # templates() names it after the slug
    assert conn.execute("SELECT name FROM projects WHERE id = %s", (pid,)).fetchone() == ("Ai engineering",)


def test_start_from_template_pauses_at_capacity(conn):
    templates(conn)
    uid = user(conn)
    conn.execute("CREATE OR REPLACE FUNCTION tutor.capacity_paused() RETURNS boolean LANGUAGE sql AS 'SELECT true'")
    with pytest.raises(psycopg.errors.RaiseException, match="Starter content is temporarily unavailable"):
        call(conn, uid, "SELECT tutor.start_from_template(%s)", (ASD,))


def test_browser_functions_need_a_signed_in_user(conn):
    templates(conn)
    for sql in ("SELECT tutor.my_usage()", f"SELECT tutor.start_from_template('{ASD}')",
                f"SELECT tutor.restore_starter_sources('{uuid.uuid4()}')"):
        with pytest.raises(psycopg.errors.RaiseException, match="unauthenticated"):
            call(conn, None, sql)


# --- the monthly message allowance and my_usage ---


def log(conn, uid, kind="turn", counted=True, outcome="ok", ago="0 seconds"):
    conn.execute("INSERT INTO activity_log (user_id, kind, counted, outcome, created_at) "
                 "VALUES (%s, %s, %s, %s, now() - %s::interval)", (uid, kind, counted, outcome, ago))


def test_my_usage(conn):
    templates(conn)
    ensure(conn, uid := user(conn))
    other = user(conn, "b@test")
    for row in ((), (), ("turn", True, "pending"), ("turn", True, "failed"), ("turn", True, "limit"),
                ("turn", False, "ok"), ("turn", True, "ok", "40 days"), ("project", True, "ok")):
        log(conn, uid, *row)
    log(conn, other)
    pid = project(conn, "Mine")
    for name, size, db_size in (("A", 3 * MiB, 2 * MiB), ("B", MiB, 5)):
        conn.execute("INSERT INTO sources (project_id, name, kind, origin, byte_size, db_bytes) "
                     "VALUES (%s, %s, 'pdf', 'x', %s, %s)", (pid, name, size, db_size))
    conn.execute("UPDATE sources SET db_bytes = 999, byte_size = 999 WHERE template_source_id IS NOT NULL")
    assert call(conn, uid, "SELECT tutor.my_usage()") == {
        "plan": "free",
        "messages": {"used": 3, "max": 100, "resets_on": resets_on()},
        "projects": {"used": 1, "max": 2, "resets_on": resets_on()},
        "kb_bytes": {"used": 2 * MiB + 5, "max": 25 * MiB},
        "file_bytes": {"used": 4 * MiB, "max": 25 * MiB},
        "templates": [ASD]}


def test_limit_value(conn):
    assert conn.execute("SELECT tutor.limit_value('free', 'messages'), tutor.limit_value('free', 'projects'), "
                        "tutor.limit_value('free', 'kb_bytes'), tutor.limit_value('free', 'file_bytes')").fetchone() == (
        100, 2, 25 * MiB, 25 * MiB)


def premium(conn, uid: uuid.UUID, plan="premium") -> None:
    conn.execute("UPDATE auth.users SET raw_app_meta_data = jsonb_build_object('plan', %s::text) WHERE id = %s",
                 (plan, uid))


@pytest.mark.parametrize("plan, expected", [("premium", "premium"), ("free", "free"), ("Premium", "free"),
                                            ("gold", "free"), (None, "free")])
def test_user_plan_is_premium_only_when_app_metadata_says_exactly_premium(conn, plan, expected):
    uid = user(conn)
    if plan is not None:
        premium(conn, uid, plan)
    assert conn.execute("SELECT tutor.user_plan(%s)", (uid,)).fetchone()[0] == expected


def test_limit_value_premium_has_no_limits(conn):
    assert conn.execute("SELECT tutor.limit_value('premium', 'messages'), tutor.limit_value('premium', 'projects'), "
                        "tutor.limit_value('premium', 'kb_bytes'), tutor.limit_value('premium', 'file_bytes')"
                        ).fetchone() == (None, None, None, None)


def test_my_usage_premium(conn):
    premium(conn, uid := user(conn))
    usage = call(conn, uid, "SELECT tutor.my_usage()")
    assert usage["plan"] == "premium"
    assert usage["projects"] == {"used": 0, "max": None, "resets_on": resets_on()}
    assert usage["messages"] == {"used": 0, "max": None, "resets_on": resets_on()}
    assert usage["kb_bytes"] == usage["file_bytes"] == {"used": 0, "max": None}


BEGIN_COUNTED = "SELECT tutor.begin_turn(%s, NULL, '{}', counts => true)"


def test_a_counted_turn_takes_the_allowance_until_the_limit(conn):
    uid = user(conn)
    conn.execute("INSERT INTO activity_log (user_id, kind, counted, outcome) "
                 "SELECT %s, 'turn', true, 'ok' FROM generate_series(1, 99)", (uid,))
    first = conn.execute(BEGIN_COUNTED, (uid,)).fetchone()[0]
    assert set(first) == {"id", "today"}
    assert conn.execute(BEGIN_COUNTED, (uid,)).fetchone()[0] == {
        "error": "limit", "limit": "messages", "used": 100, "max": 100, "resets_on": resets_on()}
    assert conn.execute("SELECT counted, outcome FROM activity_log ORDER BY id DESC LIMIT 2").fetchall() == [
        (False, "limit"), (True, "pending")]
    free = conn.execute("SELECT tutor.begin_turn(%s, NULL, '{}')", (uid,)).fetchone()[0]
    assert set(free) == {"id", "today"}  # free buttons never hit the limit
    conn.execute("SELECT tutor.finish_turn(%s, 'failed', '{}')", (first["id"],))  # a failed turn stops counting
    assert set(conn.execute(BEGIN_COUNTED, (uid,)).fetchone()[0]) == {"id", "today"}


def test_premium_turns_have_no_monthly_limit_but_are_still_counted(conn):
    premium(conn, uid := user(conn))
    conn.execute("INSERT INTO activity_log (user_id, kind, counted, outcome) "
                 "SELECT %s, 'turn', true, 'ok' FROM generate_series(1, 150)", (uid,))
    begun = conn.execute(BEGIN_COUNTED, (uid,)).fetchone()[0]
    assert set(begun) == {"id", "today"} and begun["today"] == 151  # what the site-wide daily cap reads
    assert conn.execute("SELECT counted, outcome FROM activity_log WHERE id = %s", (begun["id"],)).fetchone() == (
        True, "pending")
    assert call(conn, uid, "SELECT tutor.my_usage()")["messages"]["used"] == 151


def test_parallel_turns_cannot_both_take_the_last_message(conn):
    uid = user(conn)
    conn.execute("INSERT INTO activity_log (user_id, kind, counted, outcome) "
                 "SELECT %s, 'turn', true, 'ok' FROM generate_series(1, 99)", (uid,))
    n = 6
    barrier, results = threading.Barrier(n), []

    def go():
        c = db.connect(TEST_URL)
        try:
            barrier.wait()
            results.append(c.execute(BEGIN_COUNTED, (uid,)).fetchone()[0])
        finally:
            c.close()

    threads = [threading.Thread(target=go) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted("id" in r for r in results) == [False] * (n - 1) + [True]


# --- deleting a project ---


def test_deleting_a_project_cascades_but_keeps_activity(conn):
    templates(conn)
    ensure(conn, uid := user(conn))
    pid = conn.execute("SELECT id FROM projects WHERE user_id = %s", (uid,)).fetchone()[0]
    sid = starter_rows(conn, uid)["RAG"][0]
    chat = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'T') RETURNING id",
                        (uid, pid)).fetchone()[0]
    db.record_attempt(conn, uid, chat, sid, "k", "RAG", "Q?", "A.", 1, "f")
    log(conn, uid)
    before = conn.execute("SELECT count(*) FROM activity_log WHERE user_id = %s", (uid,)).fetchone()[0]
    with conn.transaction():
        as_user(conn, uid)
        assert conn.execute("DELETE FROM projects WHERE id = %s", (pid,)).rowcount == 1
    left = conn.execute(
        "SELECT (SELECT count(*) FROM chats WHERE project_id = %(p)s), (SELECT count(*) FROM sources WHERE "
        "project_id = %(p)s), (SELECT count(*) FROM chunks WHERE source_id = %(s)s), (SELECT count(*) FROM attempts "
        "WHERE user_id = %(u)s), (SELECT count(*) FROM activity_log WHERE user_id = %(u)s)",
        {"p": pid, "s": sid, "u": uid}).fetchone()
    assert left == (0, 0, 0, 0, before)
    assert call(conn, uid, "SELECT tutor.my_usage()")["messages"]["used"] == 1  # deleting never refunds
