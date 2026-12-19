"""Step 7 (hardening): Delete my account, the clean-up job's queries (who to warn, who to delete, stuck uploads,
orphan files, capacity) and the search functions' own owner check (§4.3)."""

import json
import uuid

import psycopg
import pytest

from agents.tutor import db
from agents.tutor.tests.conftest import project, user
from agents.tutor.tests.test_projects import as_user, ensure, templates


def call(conn, uid, sql: str):
    with conn.transaction():
        as_user(conn, uid)
        return conn.execute(sql).fetchone()


def account(conn, email: str, idle_days: float | None, meta: dict | None = None,
            warned_days_ago: float | None = None) -> uuid.UUID:
    """A user who signed up `idle_days` ago with one visit then (None: just signed up, no activity rows), with
    app_metadata `meta`, warned `warned_days_ago`."""
    meta = dict(meta or {})
    if warned_days_ago is not None:
        meta["warned_at"] = conn.execute("SELECT now() - make_interval(secs => %s)",
                                         (warned_days_ago * 86400,)).fetchone()[0].isoformat()
    uid = conn.execute("INSERT INTO auth.users (email, raw_app_meta_data, created_at) "
                       "VALUES (%s, %s, now() - make_interval(secs => %s)) RETURNING id",
                       (email, json.dumps(meta), (idle_days or 0) * 86400)).fetchone()[0]
    if idle_days is not None:
        conn.execute("INSERT INTO activity_log (user_id, kind, created_at) "
                     "VALUES (%s, 'visit', now() - make_interval(secs => %s))", (uid, idle_days * 86400))
    return uid


def due(conn, only: uuid.UUID | None = None) -> dict:
    out = conn.execute("SELECT tutor.cleanup_accounts(%s)", (only,)).fetchone()[0]
    out["by_email"] = {a["email"]: a["state"] for a in out["accounts"]}
    return out


# --- delete_my_account ---


def test_delete_my_account_writes_one_request_for_the_caller(conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    for _ in range(2):
        call(conn, a, "SELECT tutor.delete_my_account()")
    rows = conn.execute("SELECT user_id FROM activity_log WHERE kind = 'delete_request'").fetchall()
    assert rows == [(a,)]
    assert due(conn)["by_email"] == {"a@test": "delete_request"}
    assert b not in [r[0] for r in rows]


def test_delete_my_account_needs_a_signed_in_user(conn):
    with pytest.raises(psycopg.errors.RaiseException, match="unauthenticated"):
        call(conn, None, "SELECT tutor.delete_my_account()")


# --- cleanup_accounts: the warning and deletion rules ---


def test_warns_everyone_idle_38_days_or_more_not_only_a_window(conn):
    account(conn, "active@test", 2)
    account(conn, "day37@test", 37.9)
    account(conn, "day38@test", 38.1)
    account(conn, "day90@test", 90)  # step shipped late: still warned, never deleted unwarned
    account(conn, "signup-only@test", None)  # no activity rows: the clock starts at sign-up (just now)
    out = due(conn)
    assert out["by_email"] == {"day90@test": "warn", "day38@test": "warn"}
    assert [a["email"] for a in out["accounts"]] == ["day90@test", "day38@test"]  # longest idle first
    assert (out["free_accounts"], out["ever_warned"]) == (5, False)


def test_last_activity_falls_back_to_sign_up(conn):
    conn.execute("INSERT INTO auth.users (email, created_at) VALUES ('old@test', now() - interval '40 days')")
    assert due(conn)["by_email"] == {"old@test": "warn"}


def test_deletes_only_after_a_warning_7_days_old_and_idle_since(conn):
    account(conn, "warned-8d@test", 50, warned_days_ago=8)
    account(conn, "warned-6d@test", 50, warned_days_ago=6.9)  # not yet
    came_back = account(conn, "came-back@test", 90, warned_days_ago=45)
    conn.execute("INSERT INTO activity_log (user_id, kind, created_at) VALUES (%s, 'visit', now() - interval '39 days')",
                 (came_back,))  # after the warning: cancels it; idle 39 days again → a new warning
    account(conn, "fresh-after-warning@test", 1, warned_days_ago=10)
    out = due(conn)
    assert out["by_email"] == {"warned-8d@test": "delete_inactive", "came-back@test": "warn"}
    assert out["ever_warned"] is True


def test_never_delete_and_premium_are_never_listed(conn):
    nd = account(conn, "owner@test", 200, {"never_delete": True}, warned_days_ago=100)
    conn.execute("INSERT INTO activity_log (user_id, kind) VALUES (%s, 'delete_request')", (nd,))  # never touched
    account(conn, "premium@test", 200, {"plan": "premium"}, warned_days_ago=100)
    paid = account(conn, "premium-leaving@test", 1, {"plan": "premium"})
    conn.execute("INSERT INTO activity_log (user_id, kind) VALUES (%s, 'delete_request')", (paid,))
    out = due(conn)
    assert out["by_email"] == {"premium-leaving@test": "delete_request"}  # a request is honoured on any plan
    assert out["free_accounts"] == 0


def test_only_user_rechecks_one_account(conn):
    a = account(conn, "a@test", 50, warned_days_ago=8)
    account(conn, "b@test", 50)
    assert due(conn, a)["by_email"] == {"a@test": "delete_inactive"}
    conn.execute("INSERT INTO activity_log (user_id, kind) VALUES (%s, 'visit')", (a,))  # came back
    assert due(conn, a)["accounts"] == []


def test_lists_what_a_deletion_removes_and_the_failed_days(conn):
    templates(conn)
    a = account(conn, "a@test", 50, {"warn_failed_days": ["2026-12-01"]})
    ensure(conn, a)  # a visit: make it idle again
    conn.execute("UPDATE activity_log SET created_at = now() - interval '50 days' WHERE user_id = %s", (a,))
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, byte_size) VALUES (%s, 'Mine', 'pdf', 'm', 300)",
                 (project(conn, "Own", "a@test"),))
    (row,) = due(conn)["accounts"]
    assert (row["state"], row["passages"], row["file_bytes"], row["failed_days"]) == ("warn", 4, 300, ["2026-12-01"])


# --- stuck uploads, orphan files, capacity ---


@pytest.fixture
def storage(conn):
    """A stand-in for Supabase's storage.objects (the columns the job reads), dropped afterwards."""
    conn.execute("CREATE SCHEMA IF NOT EXISTS storage; DROP TABLE IF EXISTS storage.objects; "
                 "CREATE TABLE storage.objects (bucket_id text, name text, created_at timestamptz DEFAULT now(), "
                 "metadata jsonb)")
    yield lambda bucket, name, age_min=120, size=10: conn.execute(
        "INSERT INTO storage.objects (bucket_id, name, created_at, metadata) "
        "VALUES (%s, %s, now() - make_interval(mins => %s), %s)", (bucket, name, age_min, json.dumps({"size": size})))
    conn.execute("DROP SCHEMA storage CASCADE")


def pending(conn, pid: uuid.UUID, name: str, age_min: int) -> uuid.UUID:
    return conn.execute(
        "INSERT INTO sources (project_id, name, kind, origin, created_at, ingested_at) "
        "VALUES (%s, %s, 'pdf', 'x', now() - make_interval(mins => %s), now() - make_interval(mins => %s)) "
        "RETURNING id", (pid, name, age_min, age_min)).fetchone()[0]


def test_stuck_pending_sources_and_no_storage(conn):
    a = user(conn, "a@test")
    pid = project(conn, "P", "a@test")
    old, new = pending(conn, pid, "old", 31), pending(conn, pid, "new", 5)
    retried = pending(conn, pid, "retried", 120)
    conn.execute("UPDATE sources SET job_started_at = now() - interval '1 minute' WHERE id = %s", (retried,))
    out = conn.execute("SELECT tutor.cleanup_files()").fetchone()[0]
    assert out == {"stuck": [{"id": str(old), "user_id": str(a)}], "orphans": []}  # no storage schema: no files
    assert conn.execute("SELECT tutor.fail_stuck_sources(%s)", ([old, new, retried],)).fetchone() == (1,)
    assert dict(conn.execute("SELECT name, status FROM sources")) == {"old": "failed", "new": "pending",
                                                                       "retried": "pending"}
    assert conn.execute("SELECT meta->>'error' FROM sources WHERE id = %s", (old,)).fetchone() == ("stuck",)


def test_orphan_files_are_those_matching_no_source_of_that_user(conn, storage):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    sa = conn.execute("INSERT INTO sources (project_id, name, kind, origin, status) "
                      "VALUES (%s, 'A', 'pdf', 'a', 'ready') RETURNING id", (project(conn, "P", "a@test"),)).fetchone()[0]
    gone = uuid.uuid4()
    storage("kb-files", f"{a}/{sa}.pdf")  # a's own source: kept
    storage("kb-files", f"{b}/{sa}.pdf")  # a's source id under b's folder: orphan
    storage("kb-files", f"{a}/{gone}.md")  # source deleted: orphan
    storage("kb-files", f"{a}/{uuid.uuid4()}.pdf", age_min=10)  # too new (an upload in flight): kept
    storage("other-bucket", f"{a}/{gone}.md")
    out = conn.execute("SELECT tutor.cleanup_files()").fetchone()[0]
    assert sorted(out["orphans"]) == sorted([f"{b}/{sa}.pdf", f"{a}/{gone}.md"])


def test_capacity_usage_counts_database_and_every_bucket(conn, storage):
    storage("kb-files", "a/b.pdf", size=1000)
    storage("avatars", "x.png", size=24)
    cap = conn.execute("SELECT tutor.capacity_usage()").fetchone()[0]
    assert (cap["file_bytes"], cap["file_max"], cap["db_max"]) == (1024, 1024 ** 3, 500 * 1024 ** 2)
    assert cap["db_bytes"] > 0


def test_cleanup_functions_are_service_role_only(conn):
    for fn in ("cleanup_accounts", "cleanup_files", "fail_stuck_sources", "capacity_usage"):
        privs = conn.execute(
            "SELECT has_function_privilege('service_role', p.oid, 'EXECUTE'), "
            "has_function_privilege('authenticated', p.oid, 'EXECUTE'), "
            "has_function_privilege('tutor_agent', p.oid, 'EXECUTE') "
            "FROM pg_proc p WHERE p.pronamespace = 'tutor'::regnamespace AND p.proname = %s", (fn,)).fetchone()
        assert privs == (True, False, False), fn


# --- the search functions' owner check (§4.3) ---


def test_search_functions_serve_only_the_users_own_project(conn):
    templates(conn)
    a, b = user(conn, "a@test"), user(conn, "b@test")
    ensure(conn, a)
    pa = conn.execute("SELECT id FROM projects WHERE user_id = %s", (a,)).fetchone()[0]
    src, key = conn.execute("SELECT c.source_id, c.section_key FROM chunks c JOIN sources s ON s.id = c.source_id "
                            "WHERE s.project_id = %s LIMIT 1", (pa,)).fetchone()
    assert db.mastery(conn, pa, a) and db.mastery(conn, pa, b) == {}
    store = db.local(conn)
    assert store.quiz_material(src, key, a, 3)[0] and store.quiz_material(src, key, b, 3)[0] == []
    # A chat of b's that points into a's project (only possible past RLS) can't be claimed, so nothing searches it.
    chat = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 't') RETURNING id",
                        (b, pa)).fetchone()[0]
    assert db.claim_chat(conn, chat, b) is None
    own = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 't') RETURNING id",
                       (a, pa)).fetchone()[0]
    assert db.claim_chat(conn, own, a) not in (None, db.BUSY)
