"""Per-user projects (step 2): the one-time data migration, starter seeding, and what search may see."""

import json
import threading
import uuid

import psycopg
import pytest

from agents.tutor import db
from agents.tutor import store as stores
from agents.tutor.agent_token import agent_token
from agents.tutor.tests.conftest import JWT_SECRET, TEST_URL, project, user
from agents.tutor.tests.test_server import rest_url, wait_for_functions  # noqa: F401 (rest_url is a fixture)

DIM = 1536
ASD, AIE = "agentic-system-design", "ai-engineering"
HI = "https://www.hellointerview.com/learn/agentic-system-design/"


def unit(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def chunk(conn, sid: uuid.UUID, ord_: int, key: str, node_path: str, text: str = "Invented filler.", vec=None,
          url: str | None = None, version: int = 1) -> None:
    chapter = node_path.split(" › ")[0]
    conn.execute(
        "INSERT INTO chunks (source_id, version, ord, section_key, url, node_path, section_path, chapter, text, "
        "embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (sid, version, ord_, key, url, node_path, chapter if url else node_path, chapter, text, vec or unit(ord_)))


def as_user(conn, uid: uuid.UUID | None) -> None:
    """Role authenticated with a JWT for uid, for the rest of the current transaction."""
    conn.execute("SET LOCAL ROLE authenticated")
    conn.execute("SELECT set_config('request.jwt.claims', %s, true)",
                 (json.dumps({"sub": str(uid)} if uid else {}),))


def ensure(conn, uid: uuid.UUID) -> None:
    with conn.transaction():
        as_user(conn, uid)
        conn.execute("SELECT tutor.ensure_starter_projects()")


def owned(conn, uid: uuid.UUID) -> list[tuple]:
    """(name, template slug it came from, source count, chunk count) of the user's projects, by name."""
    return conn.execute(
        "SELECT p.name, t.template_slug, (SELECT count(*) FROM sources s WHERE s.project_id = p.id)::int, "
        "(SELECT count(*) FROM chunks c JOIN sources s ON s.id = c.source_id WHERE s.project_id = p.id)::int "
        "FROM projects p LEFT JOIN projects t ON t.id = p.template_id WHERE p.user_id = %s ORDER BY t.template_slug, p.name",
        (uid,)).fetchall()


def activity(conn, uid: uuid.UUID) -> list[str]:
    return [k for (k,) in conn.execute("SELECT kind FROM activity_log WHERE user_id = %s ORDER BY id", (uid,))]


# --- the one-time data migration (§4.6 "Existing users") ---

# Today's production schema (before step 2), as `tutor migrate` left it: global project names, no per-user columns.
OLD_SCHEMA = """
CREATE TABLE projects (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE sources (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')), origin text NOT NULL,
  ingested_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX sources_project_name ON sources (project_id, lower(name));
CREATE TABLE chunks (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, ord int NOT NULL, section_key text NOT NULL, url text,
  node_path text NOT NULL, section_path text NOT NULL, chapter text NOT NULL, page_start int, page_end int,
  text text NOT NULL, embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX chunks_tsv ON chunks USING gin (tsv);
CREATE UNIQUE INDEX chunks_source_ord ON chunks (source_id, ord);
CREATE TABLE chats (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, title text NOT NULL,
  history jsonb NOT NULL DEFAULT '[]', created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(), busy_until timestamptz, turn_state jsonb NOT NULL DEFAULT '{}');
CREATE TABLE attempts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE, chat_id uuid REFERENCES chats ON DELETE SET NULL,
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, section_key text NOT NULL, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
CREATE TABLE activity_log (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, user_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('turn', 'project', 'visit', 'seed', 'delete_request')),
  counted boolean NOT NULL DEFAULT false,
  outcome text NOT NULL DEFAULT 'ok' CHECK (outcome IN ('pending', 'ok', 'failed', 'limit')),
  chat_id uuid, created_at timestamptz NOT NULL DEFAULT now(), meta jsonb NOT NULL DEFAULT '{}');
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
GRANT USAGE ON SCHEMA tutor TO authenticated;
GRANT SELECT ON projects TO authenticated;
CREATE POLICY projects_read ON projects FOR SELECT TO authenticated USING (true);
"""

# Hello Interview's lessons in ingest (file name) order, which isn't course order; one lesson the order doesn't know.
LESSONS = [("core-concepts/rag", "RAG", 2), ("in-a-hurry/introduction", "Introduction", 1),
           ("problem-breakdowns/support-agent", "Support Agent", 1), ("extra/bonus", "Bonus", 1),
           ("in-a-hurry/delivery", "Delivery Framework", 1)]
COURSE_ORDER = ["Introduction", "Delivery Framework", "RAG", "Support Agent", "Bonus"]


def old_database(conn) -> dict:
    """The old schema with data shaped like production: two shared projects (one web source of lessons, one PDF),
    three users (one with no chats), chats and attempts in both projects."""
    conn.execute("DROP SCHEMA tutor CASCADE")
    conn.execute("CREATE SCHEMA tutor")
    conn.execute(OLD_SCHEMA)
    ids = {email: user(conn, email) for email in ("a@test", "b@test", "c@test")}
    asd = conn.execute("INSERT INTO projects (name) VALUES ('Agentic system design') RETURNING id").fetchone()[0]
    aie = conn.execute("INSERT INTO projects (name) VALUES ('AI engineering') RETURNING id").fetchone()[0]
    hi = conn.execute("INSERT INTO sources (project_id, name, kind, origin) VALUES (%s, 'Hello Interview', 'web', "
                      "'data/web/hello-interview') RETURNING id", (asd,)).fetchone()[0]
    book = conn.execute("INSERT INTO sources (project_id, name, kind, origin) VALUES (%s, 'AI Engineering', 'pdf', "
                        "'ai-engineering.pdf') RETURNING id", (aie,)).fetchone()[0]
    ord_ = 0
    for path, title, n in LESSONS:
        for i in range(n):
            node = title if i == 0 else f"{title} › Part {i}"
            conn.execute(
                "INSERT INTO chunks (source_id, ord, section_key, url, node_path, section_path, chapter, text, "
                "embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, 'Invented lesson text.', %s::vector)",
                (hi, ord_, HI + path, HI + path, node, title, title, unit(ord_)))
            ord_ += 1
    for i in range(3):
        conn.execute("INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, page_start, "
                     "page_end, text, embedding) VALUES (%s, %s, '1. Intro › A', '1. Intro › A', '1. Intro › A', "
                     "'1. Intro', 1, 1, 'Invented book text.', %s::vector)", (book, i, unit(100 + i)))
    a, b = ids["a@test"], ids["b@test"]

    def chat(uid, pid):
        return conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'T') RETURNING id",
                            (uid, pid)).fetchone()[0]

    a_asd = chat(a, asd)
    chat(a, asd)
    chat(a, aie)
    b_aie = chat(b, aie)

    def attempt(uid, chat_id, sid, key, path):
        conn.execute("INSERT INTO attempts (user_id, chat_id, source_id, section_key, section_path, question, "
                     "user_answer, score, feedback) VALUES (%s, %s, %s, %s, %s, 'Q?', 'A.', 1, 'f')",
                     (uid, chat_id, sid, key, path))

    attempt(a, a_asd, hi, HI + "core-concepts/rag", "RAG")
    attempt(a, None, hi, HI + "in-a-hurry/introduction", "Introduction")
    attempt(b, None, hi, HI + "problem-breakdowns/support-agent", "Support Agent")
    attempt(b, b_aie, book, "1. Intro › A", "1. Intro › A")
    return {"users": ids, "asd": asd, "aie": aie}


def per_user_counts(conn) -> dict:
    return {u: (c, a) for u, c, a in conn.execute(
        "SELECT u.email, (SELECT count(*) FROM chats c WHERE c.user_id = u.id), "
        "(SELECT count(*) FROM attempts a WHERE a.user_id = u.id) FROM auth.users u")}


def snapshot(conn) -> dict:
    return {t: sorted(map(str, conn.execute(f"SELECT * FROM tutor.{t}").fetchall()))
            for t in ("projects", "sources", "chats", "attempts", "activity_log")} | {
        "chunks": conn.execute("SELECT count(*), count(DISTINCT source_id) FROM chunks").fetchone(),
        "constraints": sorted(conn.execute("SELECT conrelid::regclass::text, conname FROM pg_constraint "
                                           "WHERE connamespace = 'tutor'::regnamespace").fetchall())}


def test_migration_gives_every_user_their_own_copies(conn):
    old = old_database(conn)
    before = per_user_counts(conn)
    db.migrate(conn)
    assert per_user_counts(conn) == before == {"a@test": (3, 2), "b@test": (1, 2), "c@test": (0, 0)}

    # the shared projects are now ownerless templates, and only they are
    assert conn.execute("SELECT id, name, template_slug FROM projects WHERE user_id IS NULL ORDER BY template_slug"
                        ).fetchall() == [(old["asd"], "Agentic system design", ASD), (old["aie"], "AI engineering", AIE)]
    assert conn.execute("SELECT count(*) FROM pg_constraint WHERE conname = 'projects_owner'").fetchone() == (1,)
    assert {r[0] for r in conn.execute("SELECT policyname FROM pg_policies WHERE tablename = 'projects'")} == {
        "projects_select", "projects_update", "projects_delete"}  # the old read-everything policy is gone

    # Hello Interview is one source per lesson, in course order; AI Engineering is its own collection
    lessons = conn.execute(
        "SELECT s.name, s.kind, s.origin, s.status, s.meta, (SELECT count(*) FROM chunks c WHERE c.source_id = s.id) "
        "FROM sources s WHERE s.project_id = %s ORDER BY (s.meta->>'sort_order')::int", (old["asd"],)).fetchall()
    assert [r[0] for r in lessons] == COURSE_ORDER
    by_title = {path: title for path, title, _ in LESSONS}
    assert [(r[1], r[2], r[3], r[4], r[5]) for r in lessons] == [
        ("web", HI + next(p for p, t in by_title.items() if t == title), "ready",
         {"collection": "Hello Interview", "sort_order": n, "passages": next(c for _, t, c in LESSONS if t == title)},
         next(c for _, t, c in LESSONS if t == title)) for n, title in enumerate(COURSE_ORDER, start=1)]
    assert conn.execute("SELECT name, status, meta FROM sources WHERE project_id = %s", (old["aie"],)).fetchall() == [
        ("AI Engineering", "ready", {"collection": "AI Engineering", "sort_order": 1, "passages": 3})]
    assert conn.execute("SELECT DISTINCT version FROM chunks").fetchall() == [(1,)]

    # every user owns a copy of both, with their chats and quiz history moved in
    for email, uid in old["users"].items():
        assert owned(conn, uid) == [("Agentic system design", ASD, 5, 6), ("AI engineering", AIE, 1, 3)], email
        assert activity(conn, uid) == ["seed", "visit", "legacy"]  # legacy: may Start from AI Engineering (step 3)
    a, b = old["users"]["a@test"], old["users"]["b@test"]
    assert dict(conn.execute(
        "SELECT p.name, count(*) FROM chats c JOIN projects p ON p.id = c.project_id AND p.user_id = c.user_id "
        "WHERE c.user_id = %s GROUP BY p.name", (a,)).fetchall()) == {
        "AI engineering": 1, "Agentic system design": 2}
    for uid in (a, b):  # each attempt now sits on the user's own copy of the lesson it was about
        rows = conn.execute(
            "SELECT s.name, a.section_key, p.user_id, t.id IS NOT NULL FROM attempts a JOIN sources s ON s.id = a.source_id "
            "JOIN projects p ON p.id = s.project_id LEFT JOIN sources t ON t.id = s.template_source_id "
            "WHERE a.user_id = %s ORDER BY s.name", (uid,)).fetchall()
        assert all(owner == uid and copied for _, _, owner, copied in rows)
        assert all(key == "1. Intro › A" or key.startswith(HI) and by_title[key.removeprefix(HI)] == name
                   for name, key, _, _ in rows)
    assert {r[0] for r in conn.execute("SELECT s.name FROM attempts a JOIN sources s ON s.id = a.source_id "
                                       "WHERE a.user_id = %s", (b,))} == {"Support Agent", "AI Engineering"}

    # a second run changes nothing
    after = snapshot(conn)
    db.migrate(conn)
    assert snapshot(conn) == after


def test_migration_refuses_to_lose_quiz_history(conn):
    old_database(conn)
    a = user(conn, "a@test")
    hi = conn.execute("SELECT id FROM sources WHERE name = 'Hello Interview'").fetchone()[0]
    conn.execute("INSERT INTO attempts (user_id, source_id, section_key, section_path, question, user_answer, score, "
                 "feedback) VALUES (%s, %s, 'https://gone.test/x', 'Gone', 'Q?', 'A.', 1, 'f')", (a, hi))
    with pytest.raises(psycopg.errors.RaiseException, match="quiz history"):
        db.migrate(conn)
    assert conn.execute("SELECT count(*) FROM sources WHERE name = 'Hello Interview'").fetchone() == (1,)  # rolled back


def test_migration_refuses_ownerless_projects_it_doesnt_know(conn):
    old_database(conn)
    conn.execute("INSERT INTO projects (name) VALUES ('Scratch')")
    with pytest.raises(psycopg.errors.RaiseException, match="Scratch"):
        db.migrate(conn)


# --- starter seeding (§4.6 "New users") ---


def templates(conn) -> dict[str, uuid.UUID]:
    """Both starter templates: Agentic System Design with two lessons and a hidden one; AI Engineering."""
    asd = db.template_id(conn, ASD, create=True)
    conn.execute("UPDATE projects SET starter_prompts = '[\"What is RAG?\"]' WHERE id = %s", (asd,))
    for i, title in enumerate(("Introduction", "RAG", "Retired")):
        sid = db.upsert_source(conn, asd, title, "web", HI + title.lower())
        conn.execute("UPDATE sources SET meta = %s WHERE id = %s",
                     (json.dumps({"collection": "Hello Interview", "sort_order": i + 1}), sid))
        for j in range(2):
            chunk(conn, sid, j, HI + title.lower(), title if j == 0 else f"{title} › Part", vec=unit(10 * i + j),
                  url=HI + title.lower())
    conn.execute("UPDATE sources SET hidden_at = now() WHERE name = 'Retired'")
    aie = db.template_id(conn, AIE, create=True)
    chunk(conn, db.upsert_source(conn, aie, "AI Engineering", "pdf", "aie.pdf"), 0, "1. Intro", "1. Intro")
    return {ASD: asd, AIE: aie}


def test_new_user_gets_their_own_copy_of_agentic_system_design_only(conn):
    tpl = templates(conn)
    uid = user(conn)
    ensure(conn, uid)
    assert owned(conn, uid) == [("Agentic system design", ASD, 2, 4)]  # the hidden lesson isn't copied
    (pid, prompts), = conn.execute("SELECT id, starter_prompts FROM projects WHERE user_id = %s", (uid,)).fetchall()
    assert prompts == ["What is RAG?"]
    copies = conn.execute(
        "SELECT s.name, s.status, s.db_bytes, s.byte_size, s.version, s.meta = t.meta || '{\"passages\": 2}', t.project_id "
        "FROM sources s JOIN sources t ON t.id = s.template_source_id WHERE s.project_id = %s ORDER BY s.name",
        (pid,)).fetchall()
    assert copies == [("Introduction", "ready", 0, 0, 1, True, tpl[ASD]), ("RAG", "ready", 0, 0, 1, True, tpl[ASD])]
    # the passages are copies (own ids, same text and embeddings), not re-embedded
    pairs = conn.execute(
        "SELECT c.id <> o.id, c.version, c.embedding = o.embedding, c.text = o.text, c.node_path = o.node_path, "
        "c.tsv = o.tsv FROM chunks c JOIN sources s ON s.id = c.source_id "
        "JOIN chunks o ON o.source_id = s.template_source_id AND o.ord = c.ord WHERE s.project_id = %s",
        (pid,)).fetchall()
    assert pairs == [(True, 1, True, True, True, True)] * 4
    assert activity(conn, uid) == ["visit", "seed"]

    ensure(conn, uid)  # every later load: nothing new (the visit is under an hour old)
    assert owned(conn, uid) == [("Agentic system design", ASD, 2, 4)]
    assert activity(conn, uid) == ["visit", "seed"]


def test_a_deleted_starter_project_is_not_seeded_again(conn):
    templates(conn)
    uid = user(conn)
    ensure(conn, uid)
    conn.execute("DELETE FROM projects WHERE user_id = %s", (uid,))
    ensure(conn, uid)
    assert owned(conn, uid) == []  # "Start from …" (step 3) re-adds it


def test_parallel_loads_seed_once(conn):
    templates(conn)
    uid = user(conn)
    n = 6
    barrier, errors = threading.Barrier(n), []

    def load():
        c = db.connect(TEST_URL)
        try:
            barrier.wait()
            ensure(c, uid)
        except Exception as e:  # noqa: BLE001 (reported below)
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=load) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert owned(conn, uid) == [("Agentic system design", ASD, 2, 4)]
    assert activity(conn, uid).count("seed") == 1


def test_capacity_pause_skips_seeding_but_records_the_visit(conn):
    templates(conn)
    uid = user(conn)
    assert conn.execute("SELECT tutor.capacity_paused()").fetchone() == (False,)  # a test database is tiny
    conn.execute("CREATE OR REPLACE FUNCTION tutor.capacity_paused() RETURNS boolean LANGUAGE sql AS 'SELECT true'")
    ensure(conn, uid)
    assert owned(conn, uid) == [] and activity(conn, uid) == ["visit"]
    db.migrate(conn)  # puts the real function back
    conn.execute("UPDATE activity_log SET created_at = now() - interval '2 hours'")
    ensure(conn, uid)  # a later load seeds
    assert owned(conn, uid) == [("Agentic system design", ASD, 2, 4)]
    assert activity(conn, uid) == ["visit", "visit", "seed"]


def test_a_visit_is_logged_once_an_hour(conn):
    templates(conn)
    uid = user(conn)
    ensure(conn, uid)
    ensure(conn, uid)
    assert activity(conn, uid) == ["visit", "seed"]
    conn.execute("UPDATE activity_log SET created_at = now() - interval '61 minutes'")
    ensure(conn, uid)
    assert activity(conn, uid) == ["visit", "seed", "visit"]


def test_ensure_needs_a_signed_in_user(conn):
    templates(conn)
    with pytest.raises(psycopg.errors.RaiseException, match="unauthenticated"):
        ensure(conn, None)


# --- what search sees: ready, not hidden, the current version; and collections (both transports) ---


@pytest.fixture(params=["local", "rest"])
def store(request, conn, monkeypatch):
    if request.param == "local":
        yield stores.local(conn)
        return
    url, token = request.getfixturevalue("rest_url"), agent_token(JWT_SECRET)
    wait_for_functions(conn, url, token)
    monkeypatch.setattr(stores, "REST_PATH", "")  # bare PostgREST; Supabase mounts it at /rest/v1
    s = stores.rest(url, "anon-key", token)
    yield s
    s.close()


def searchable_project(conn) -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    """Lessons "RAG" and "Evals" (collection Hello Interview), a book, a hidden lesson, a pending upload and a source
    mid-refresh (version 2 is current; version 1 is the old index)."""
    pid = project(conn)
    ids = {name: db.upsert_source(conn, pid, name, kind, name) for name, kind in (
        ("RAG", "web"), ("Evals", "web"), ("Book", "pdf"), ("Hidden", "web"), ("Pending", "pdf"), ("Refreshed", "pdf"))}
    for name in ("RAG", "Evals", "Hidden"):
        conn.execute("UPDATE sources SET meta = '{\"collection\": \"Hello Interview\"}' WHERE id = %s", (ids[name],))
    conn.execute("UPDATE sources SET hidden_at = now() WHERE id = %s", (ids["Hidden"],))
    conn.execute("UPDATE sources SET status = 'pending' WHERE id = %s", (ids["Pending"],))
    conn.execute("UPDATE sources SET version = 2 WHERE id = %s", (ids["Refreshed"],))
    for i, name in enumerate(("RAG", "Evals", "Book", "Hidden", "Pending")):
        url = HI + name.lower() if name in ("RAG", "Evals", "Hidden") else None
        chunk(conn, ids[name], 0, f"{name} key", f"{name} › What", f"Invented gears text {name}.", unit(i), url=url)
    chunk(conn, ids["Refreshed"], 0, "Old key", "Old › What", "Invented gears text old.", unit(5), version=1)
    chunk(conn, ids["Refreshed"], 0, "New key", "New › What", "Invented gears text new.", unit(6), version=2)
    return pid, ids


def test_search_sees_only_ready_unhidden_current_chunks(conn, store):
    pid, ids = searchable_project(conn)
    uid = user(conn)
    hits = store.search(pid, "gears", unit(0), k=20)
    assert sorted(h.text for h in hits) == ["Invented gears text Book.", "Invented gears text Evals.",
                                            "Invented gears text RAG.", "Invented gears text new."]
    assert [h.source for h in store.search(pid, "gears", unit(0), source_ids=[ids["Hidden"], ids["RAG"]])] == ["RAG"]
    catalog = store.catalog(pid)
    assert catalog.sources == {n: ids[n] for n in ("Book", "Evals", "RAG", "Refreshed")}
    assert catalog.collections == {"Hello Interview": [ids["Evals"], ids["RAG"]]}
    assert catalog.chapters() == ["Book", "Evals", "New", "RAG"]
    assert {s.section_key for s in store.mastery(pid, uid)} == {"RAG key", "Evals key", "Book key", "New key"}
    assert store.quiz_material(ids["Refreshed"], "Old key", uid, 3) == ([], [])
    assert store.quiz_material(ids["Hidden"], "Hidden key", uid, 3) == ([], [])
    assert [r[4] for r in store.quiz_material(ids["Refreshed"], "New key", uid, 3)[0]] == ["Invented gears text new."]
    assert store.section_ref(pid, "Hidden", "Hidden") is None
    assert store.section_ref(pid, "Refreshed", "Old › What") is None
    assert store.section_ref(pid, "Refreshed", "New › What") == (ids["Refreshed"], "New key")

