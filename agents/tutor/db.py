"""Database: config, schema, migration and connection; projects and sources; quiz picks. The queries a chat runs are
Postgres functions (functions.sql) called through store.Store; the helpers here wrap them for the CLI and tests.
"""

import os
import random
import uuid
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter

from agents.tutor.store import BUSY, LAST_N, Busy, Chat, Claim, Hit, Section, local  # noqa: F401 (re-exported)

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")  # no default: it names the shared Supabase database
NO_DATABASE_URL = "DATABASE_URL is not set: put the Supabase session pooler URL (port 5432) in the main checkout's .env"
EMBED_MODEL = "openai:text-embedding-3-small"
CHAT_MODEL = os.environ.get("TUTOR_CHAT_MODEL", "openai-codex:gpt-6.1-terra")

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS sources (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')), origin text NOT NULL,
  ingested_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS sources_project_name ON sources (project_id, lower(name));
CREATE TABLE IF NOT EXISTS chunks (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, ord int NOT NULL, section_key text NOT NULL, url text,
  node_path text NOT NULL, section_path text NOT NULL, chapter text NOT NULL, page_start int, page_end int,
  text text NOT NULL, embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE UNIQUE INDEX IF NOT EXISTS chunks_source_ord ON chunks (source_id, ord);
-- No vector index: ~1,500 rows, an exact scan is fast.
CREATE TABLE IF NOT EXISTS chats (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, title text NOT NULL,
  history jsonb NOT NULL DEFAULT '[]', created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  busy_until timestamptz,  -- a turn is answering until then (claim_chat); NULL or past: free
  turn_state jsonb NOT NULL DEFAULT '{}');  -- {mode, suggestions, quiz_section, hint_used}, saved with each turn
CREATE TABLE IF NOT EXISTS attempts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  chat_id uuid REFERENCES chats ON DELETE SET NULL,  -- null for CLI attempts
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, section_key text NOT NULL, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
-- One row per turn (later also project creation, visit, seeding or deletion request): the site-wide daily cap counts
-- today's 'turn' rows. user_id has no foreign key, so rows survive account deletion; they hold no content. Browser has
-- no access.
CREATE TABLE IF NOT EXISTS activity_log (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, user_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('turn', 'project', 'visit', 'seed', 'delete_request')),
  counted boolean NOT NULL DEFAULT false,  -- uses a monthly allowance
  outcome text NOT NULL DEFAULT 'ok' CHECK (outcome IN ('pending', 'ok', 'failed', 'limit')),
  chat_id uuid, created_at timestamptz NOT NULL DEFAULT now(),
  meta jsonb NOT NULL DEFAULT '{}');  -- turns: {via, button, mode, latency_ms, input_tokens, output_tokens}
"""

# DDL that locks tables (ACCESS EXCLUSIVE): run only by `tutor migrate`, never on every CLI start or by the server.
MIGRATION = """
-- An attempts table from before per-user quizzes lacks these; live Supabase had it empty, so NOT NULL is safe.
ALTER TABLE attempts ADD COLUMN IF NOT EXISTS user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE;
ALTER TABLE attempts ADD COLUMN IF NOT EXISTS chat_id uuid;
ALTER TABLE chats ADD COLUMN IF NOT EXISTS busy_until timestamptz;
ALTER TABLE chats ADD COLUMN IF NOT EXISTS turn_state jsonb NOT NULL DEFAULT '{}';
DROP TABLE IF EXISTS usage;  -- the daily cap now counts today's activity_log 'turn' rows
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname = 'attempts_chat_id_fkey'
                 AND conrelid = 'attempts'::regclass) THEN
    ALTER TABLE attempts ADD CONSTRAINT attempts_chat_id_fkey FOREIGN KEY (chat_id) REFERENCES chats ON DELETE SET NULL;
  END IF;
END $$;
-- The browser's transcript: user prompts and assistant text from ModelMessagesTypeAdapter JSON, in order.
-- security_invoker, so the caller's RLS on chats applies.
CREATE OR REPLACE VIEW chat_messages WITH (security_invoker = true) AS
SELECT c.id AS chat_id, row_number() OVER (PARTITION BY c.id ORDER BY m.i, p.j) AS ord,
       CASE m.msg->>'kind' WHEN 'request' THEN 'user' ELSE 'assistant' END AS role, p.part->>'content' AS text
FROM chats c, jsonb_array_elements(c.history) WITH ORDINALITY m(msg, i),
     jsonb_array_elements(m.msg->'parts') WITH ORDINALITY p(part, j)
WHERE ((m.msg->>'kind' = 'request' AND p.part->>'part_kind' = 'user-prompt')
    OR (m.msg->>'kind' = 'response' AND p.part->>'part_kind' = 'text'))
  AND jsonb_typeof(p.part->'content') = 'string';
"""

# Browser access (role `authenticated`, via PostgREST). The agent connects as the owner and bypasses RLS.
# Revoke first so a re-run leaves exactly these grants (a column grant does not narrow an old table grant).
RLS = """
REVOKE ALL ON ALL TABLES IN SCHEMA tutor FROM anon, authenticated;
GRANT USAGE ON SCHEMA tutor TO authenticated;
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chats ENABLE ROW LEVEL SECURITY;
ALTER TABLE attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE activity_log ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON projects, chat_messages TO authenticated;
GRANT SELECT, INSERT, DELETE, UPDATE (title) ON chats TO authenticated;
GRANT SELECT ON attempts TO authenticated;
DROP POLICY IF EXISTS projects_read ON projects;
CREATE POLICY projects_read ON projects FOR SELECT TO authenticated USING (true);
DROP POLICY IF EXISTS chats_select ON chats;
CREATE POLICY chats_select ON chats FOR SELECT TO authenticated USING (user_id = auth.uid());
DROP POLICY IF EXISTS chats_insert ON chats;
CREATE POLICY chats_insert ON chats FOR INSERT TO authenticated
  WITH CHECK (user_id = auth.uid() AND history = '[]' AND turn_state = '{}');
DROP POLICY IF EXISTS chats_update ON chats;
CREATE POLICY chats_update ON chats FOR UPDATE TO authenticated
  USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
DROP POLICY IF EXISTS chats_delete ON chats;
CREATE POLICY chats_delete ON chats FOR DELETE TO authenticated USING (user_id = auth.uid());
DROP POLICY IF EXISTS attempts_select ON attempts;
CREATE POLICY attempts_select ON attempts FOR SELECT TO authenticated USING (user_id = auth.uid());
"""

# Every agent shares one Postgres database, each in its own schema. Supabase installs extensions in schema
# `extensions`; plain Postgres puts them in `public`. A schema on the search_path that does not exist is ignored.
SCHEMA_NAME = "tutor"
_SEARCH_PATH = f"{SCHEMA_NAME}, extensions, public"

# evals.py's default --project.
DEFAULT_EVAL_PROJECT = "AI engineering"


def _ensure_vector(conn: psycopg.Connection) -> None:
    """Create the vector extension only if no schema has it: in `extensions` when that schema exists, else `public`."""
    if conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone():
        return
    has_ext_schema = conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'extensions'").fetchone()
    conn.execute(f"CREATE EXTENSION vector SCHEMA {'extensions' if has_ext_schema else 'public'}")


CONNECT_TIMEOUT_S = 10


class MissingDatabaseURL(RuntimeError):
    pass


def connect(url: str | None = None) -> psycopg.Connection:
    url = url or DATABASE_URL
    if not url:
        raise MissingDatabaseURL(NO_DATABASE_URL)
    conn = psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S)
    conn.execute(f"SET search_path TO {_SEARCH_PATH}")  # a SET, not a startup option: poolers may drop those
    _ensure_vector(conn)  # register_vector needs the type; a fresh database has no extension yet
    register_vector(conn)
    return conn


def init_db(conn: psycopg.Connection) -> None:
    """Create the schema, extension and missing tables; existing data is kept. No-ops, no locks, when all exist."""
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_NAME}")
    _ensure_vector(conn)
    conn.execute(SCHEMA)


LOCK_TIMEOUT = "5s"  # fail fast rather than queue behind a live turn (and stall every turn queued behind migrate)


def migrate(conn: psycopg.Connection) -> None:
    """init_db, then the locking DDL: old-table columns, the transcript view, browser grants and RLS, and the agent's
    functions with role tutor_agent."""
    init_db(conn)
    with conn.transaction():
        conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        conn.execute(MIGRATION)
        conn.execute(RLS)
        conn.execute(FUNCTIONS_SQL)  # with its REVOKE, in this transaction


def reset_schema(conn: psycopg.Connection) -> None:
    conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE")
    migrate(conn)


# --- projects and sources ---


def create_project(conn: psycopg.Connection, name: str) -> uuid.UUID:
    try:
        return conn.execute("INSERT INTO projects (name) VALUES (%s) RETURNING id", (name,)).fetchone()[0]
    except psycopg.errors.UniqueViolation:
        raise ValueError(f"project {name!r} already exists") from None


def list_projects(conn: psycopg.Connection) -> list[tuple[str, int]]:
    """(name, source count) for every project, by name."""
    return conn.execute(
        "SELECT p.name, count(s.id)::int FROM projects p LEFT JOIN sources s ON s.project_id = p.id "
        "GROUP BY p.id ORDER BY p.name").fetchall()


def project_id(conn: psycopg.Connection, name: str | None) -> uuid.UUID:
    """The named project's id; None means the only project. Errors list the projects to choose from."""
    rows = conn.execute("SELECT id, name FROM projects ORDER BY name").fetchall()
    names = ", ".join(n for _, n in rows) or "none yet"
    if name is None:
        if len(rows) == 1:
            return rows[0][0]
        raise ValueError(f"pick a project with --project; projects: {names}")
    for id_, n in rows:
        if n == name:
            return id_
    raise ValueError(f"no project named {name!r}; projects: {names}")


def upsert_source(conn: psycopg.Connection, project_id: uuid.UUID, name: str, kind: Literal["pdf", "web"],
                  origin: str) -> uuid.UUID:
    """Create the source, or refresh origin and ingested_at of an existing one, keeping its id."""
    return conn.execute(
        "INSERT INTO sources (project_id, name, kind, origin) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (project_id, lower(name)) DO UPDATE SET origin = EXCLUDED.origin, ingested_at = now() RETURNING id",
        (project_id, name, kind, origin),
    ).fetchone()[0]


def remove_source(conn: psycopg.Connection, project_id: uuid.UUID, name: str) -> None:
    """Delete the source with its chunks and attempts (cascade)."""
    if conn.execute("DELETE FROM sources WHERE project_id = %s AND lower(name) = lower(%s)", (project_id, name)).rowcount == 0:
        raise ValueError(f"no source named {name!r} in this project")


# --- the agent's queries: Postgres functions (functions.sql), called through store.Store ---

FUNCTIONS_SQL = (Path(__file__).parent / "functions.sql").read_text()


def search(conn: psycopg.Connection, project_id: uuid.UUID, query: str, query_vec: list[float], k: int = 6, n: int = 30,
           source_id: uuid.UUID | None = None, section_prefix: str | None = None) -> list[Hit]:
    return local(conn).search(project_id, query, query_vec, k, n, source_id, section_prefix)


def claim_chat(conn: psycopg.Connection, chat_id: uuid.UUID, user_id: uuid.UUID) -> Claim | Busy | None:
    return local(conn).claim_chat(chat_id, user_id)


def release_chat(conn: psycopg.Connection, claim: Claim) -> None:
    local(conn).release_chat(claim)


def append_history(conn: psycopg.Connection, chat_id: uuid.UUID, user_id: uuid.UUID, expected_len: int,
                   new_messages: list[ModelMessage]) -> bool:
    return local(conn).append_history(chat_id, user_id, expected_len, new_messages)


def record_attempt(conn: psycopg.Connection, user_id: uuid.UUID, chat_id: uuid.UUID | None, source_id: uuid.UUID,
                   section_key: str, section_path: str, question: str, user_answer: str, score: int,
                   feedback: str) -> None:
    local(conn).record_attempt(user_id, chat_id, source_id, section_key, section_path, question, user_answer, score,
                               feedback)


def mastery(conn: psycopg.Connection, project_id: uuid.UUID, user_id: uuid.UUID) -> dict[Section, float | None]:
    """Every current section of the project (from chunks) -> mean of the user's last 3 scores, or None if never
    asked."""
    return local(conn).mastery(project_id, user_id)


def save_history(conn: psycopg.Connection, chat_id: uuid.UUID, messages: list[ModelMessage]) -> None:
    """Overwrite a chat's history (tests and setup; turns append with append_history)."""
    conn.execute("UPDATE chats SET history = %s::jsonb, updated_at = now() WHERE id = %s",
                 (ModelMessagesTypeAdapter.dump_json(messages).decode(), chat_id))


def user_id_for(conn: psycopg.Connection, email: str) -> uuid.UUID:
    """The Supabase Auth user with this email (case-insensitive)."""
    row = conn.execute("SELECT id FROM auth.users WHERE lower(email) = lower(%s)", (email,)).fetchone()
    if row is None:
        raise ValueError(f"no user {email}")
    return row[0]


# --- quiz picks ---

MASTERED = 2.0


def _weight(m: float | None) -> float:
    if m is None or m < 1.5:
        return 3
    return 2 if m < MASTERED else 0.5


def _label(s: Section) -> str:
    return f"{s.source} › {s.section_path}".lower()


def pick_section(conn: psycopg.Connection, project_id: uuid.UUID, user_id: uuid.UUID, scope: str | None,
                 rng: random.Random, chapter: str | None = None) -> Section | None:
    return choose_section(mastery(conn, project_id, user_id), scope, rng, chapter)


def choose_section(scores: dict[Section, float | None], scope: str | None, rng: random.Random,
                   chapter: str | None = None) -> Section | None:
    """Weighted pick favouring weak or unseen sections; scope matches "source › section path" by prefix, else
    substring, case-insensitive. `chapter` instead keeps the sections whose path is that chapter or lies under it."""
    candidates = sorted(scores, key=lambda s: (s.source, s.section_path, s.section_key))
    if chapter:
        ch = chapter.lower()
        candidates = [c for c in candidates
                      if c.section_path.lower() == ch or c.section_path.lower().startswith(f"{ch} ›")]
    elif scope:
        s = scope.lower()
        candidates = ([c for c in candidates if _label(c).startswith(s)]
                      or [c for c in candidates if s in _label(c)])
    if not candidates:
        return None
    return rng.choices(candidates, [_weight(scores[c]) for c in candidates])[0]
