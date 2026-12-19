"""Database: config, schema and connection; hybrid search over chunks; per-section mastery and quiz picks.

Search fuses vector and full-text legs with reciprocal rank fusion. Mastery is the mean of the last 3 quiz scores.
"""

import os
import random
from dataclasses import dataclass
from typing import Literal

import numpy as np
import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5434/book_study")
EMBED_MODEL = "openai:text-embedding-3-small"
CHAT_MODEL = "openai-codex:gpt-6.1-terra"

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (id serial PRIMARY KEY, name text NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS sources (id serial PRIMARY KEY,
  project_id int NOT NULL REFERENCES projects ON DELETE CASCADE, name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')), origin text NOT NULL,
  ingested_at timestamptz NOT NULL DEFAULT now(), UNIQUE (project_id, name));
CREATE TABLE IF NOT EXISTS chunks (id serial PRIMARY KEY,
  source_id int NOT NULL REFERENCES sources ON DELETE CASCADE, section_key text NOT NULL, url text,
  node_path text NOT NULL, section_path text NOT NULL, chapter text NOT NULL, page_start int, page_end int,
  text text NOT NULL, embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS attempts (id serial PRIMARY KEY,
  source_id int NOT NULL REFERENCES sources ON DELETE CASCADE, section_key text NOT NULL, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT now(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
-- No vector index: ~1,500 rows, an exact scan is fast.
"""

# The single book of the pre-projects schema moves here on migration.
MIGRATED_PROJECT = "AI engineering"
MIGRATED_SOURCE = "AI Engineering"

# Runs after SCHEMA has created projects and sources; {sid} is the migrated source's id.
_MIGRATE_SQL = """
ALTER TABLE chunks ADD COLUMN source_id int, ADD COLUMN section_key text, ADD COLUMN url text,
  ALTER COLUMN page_start DROP NOT NULL, ALTER COLUMN page_end DROP NOT NULL;
ALTER TABLE attempts ADD COLUMN source_id int, ADD COLUMN section_key text;
UPDATE chunks SET source_id = {sid}, section_key = section_path;
UPDATE attempts SET source_id = {sid}, section_key = section_path;
ALTER TABLE chunks ALTER COLUMN source_id SET NOT NULL, ALTER COLUMN section_key SET NOT NULL,
  ADD FOREIGN KEY (source_id) REFERENCES sources ON DELETE CASCADE;
ALTER TABLE attempts ALTER COLUMN source_id SET NOT NULL, ALTER COLUMN section_key SET NOT NULL,
  ADD FOREIGN KEY (source_id) REFERENCES sources ON DELETE CASCADE;
"""


def connect(url: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(url or DATABASE_URL, autocommit=True)
    # register_vector needs the type to exist; a fresh database has no extension yet.
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def _is_single_book_schema(conn: psycopg.Connection) -> bool:
    """chunks exists but predates projects (no source_id column)."""
    tables = {r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()")}
    if "chunks" not in tables:
        return False
    return conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
        "AND table_name = 'chunks' AND column_name = 'source_id'").fetchone() is None


def init_db(conn: psycopg.Connection) -> None:
    """Create missing tables; existing data is kept. Moves a single-book database into one project."""
    if _is_single_book_schema(conn):
        with conn.transaction():
            conn.execute(SCHEMA)  # creates projects and sources; chunks and attempts already exist
            pid = conn.execute("INSERT INTO projects (name) VALUES (%s) RETURNING id",
                               (MIGRATED_PROJECT,)).fetchone()[0]
            sid = upsert_source(conn, pid, MIGRATED_SOURCE, "pdf", "")
            conn.execute(_MIGRATE_SQL.format(sid=int(sid)))
    conn.execute(SCHEMA)


def reset_schema(conn: psycopg.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS chunks, attempts, sources, projects")
    init_db(conn)


# --- projects and sources ---


def create_project(conn: psycopg.Connection, name: str) -> int:
    try:
        return conn.execute("INSERT INTO projects (name) VALUES (%s) RETURNING id", (name,)).fetchone()[0]
    except psycopg.errors.UniqueViolation:
        raise ValueError(f"project {name!r} already exists") from None


def list_projects(conn: psycopg.Connection) -> list[tuple[str, int]]:
    """(name, source count) for every project, by name."""
    return conn.execute(
        "SELECT p.name, count(s.id)::int FROM projects p LEFT JOIN sources s ON s.project_id = p.id "
        "GROUP BY p.id ORDER BY p.name").fetchall()


def project_id(conn: psycopg.Connection, name: str | None) -> int:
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


def upsert_source(conn: psycopg.Connection, project_id: int, name: str, kind: Literal["pdf", "web"],
                  origin: str) -> int:
    """Create the source, or refresh origin and ingested_at of an existing one, keeping its id."""
    return conn.execute(
        "INSERT INTO sources (project_id, name, kind, origin) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (project_id, name) DO UPDATE SET origin = EXCLUDED.origin, ingested_at = now() RETURNING id",
        (project_id, name, kind, origin),
    ).fetchone()[0]


def remove_source(conn: psycopg.Connection, project_id: int, name: str) -> None:
    """Delete the source with its chunks and attempts (cascade)."""
    if conn.execute("DELETE FROM sources WHERE project_id = %s AND name = %s", (project_id, name)).rowcount == 0:
        raise ValueError(f"no source named {name!r} in this project")


# --- search ---


@dataclass(frozen=True)
class Hit:
    node_path: str
    section_path: str
    page_start: int | None
    page_end: int | None
    text: str
    source: str
    url: str | None


# Both legs stay inside the project, optionally one source. The prefix arrives LIKE-escaped (backslash is LIKE's
# default escape); NULL means no filter.
_FILTER = (
    "source_id IN (SELECT id FROM sources WHERE project_id = %(pid)s) "
    "AND (%(sid)s::int IS NULL OR source_id = %(sid)s) "
    "AND (%(prefix)s::text IS NULL OR section_path LIKE %(prefix)s || '%%')"
)
_VECTOR_SQL = f"SELECT id FROM chunks WHERE {_FILTER} ORDER BY embedding <=> %(vec)s LIMIT %(n)s"
_TEXT_SQL = (
    f"SELECT id FROM chunks, websearch_to_tsquery('english', %(query)s) q WHERE tsv @@ q AND {_FILTER} "
    "ORDER BY ts_rank(tsv, q) DESC LIMIT %(n)s"
)


def rrf(rankings: list[list[int]], k: int = 60) -> list[int]:
    """Fuse rankings by sum of 1/(k + rank), rank 1-based; ties keep first appearance."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, id_ in enumerate(ranking, start=1):
            scores[id_] = scores.get(id_, 0.0) + 1 / (k + rank)
    return sorted(scores, key=lambda id_: -scores[id_])


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search(conn: psycopg.Connection, project_id: int, query: str, query_vec: list[float], k: int = 6, n: int = 30,
           source_id: int | None = None, section_prefix: str | None = None) -> list[Hit]:
    params = {
        "pid": project_id,
        "sid": source_id,
        "query": query,
        "vec": np.asarray(query_vec, dtype=np.float32),
        "n": n,
        "prefix": None if section_prefix is None else _escape_like(section_prefix),
    }
    legs = [[row[0] for row in conn.execute(sql, params).fetchall()] for sql in (_VECTOR_SQL, _TEXT_SQL)]
    ids = rrf(legs)[:k]
    if not ids:
        return []
    rows = conn.execute(
        "SELECT c.id, node_path, section_path, page_start, page_end, text, s.name, url "
        "FROM chunks c JOIN sources s ON s.id = c.source_id WHERE c.id = ANY(%s)", (ids,)
    ).fetchall()
    by_id = {row[0]: Hit(*row[1:]) for row in rows}
    return [by_id[id_] for id_ in ids]


# --- mastery ---


LAST_N = 3
MASTERED = 2.0

@dataclass(frozen=True)
class Section:
    source_id: int
    source: str
    section_key: str
    section_path: str


# Attempts key on (source_id, section_key); the display path comes from current chunks, so a renamed lesson
# shows its new title with its old attempts.
MASTERY_SQL = """
WITH ranked AS (
  SELECT source_id, section_key, score,
         row_number() OVER (PARTITION BY source_id, section_key ORDER BY asked_at DESC, id DESC) AS rn
  FROM attempts
)
SELECT c.source_id, c.source, c.section_key, c.section_path, avg(r.score)::float
FROM (SELECT DISTINCT ch.source_id, s.name AS source, ch.section_key, ch.section_path
      FROM chunks ch JOIN sources s ON s.id = ch.source_id WHERE s.project_id = %s) c
LEFT JOIN ranked r ON r.source_id = c.source_id AND r.section_key = c.section_key AND r.rn <= %s
GROUP BY c.source_id, c.source, c.section_key, c.section_path
"""


def record_attempt(conn: psycopg.Connection, source_id: int, section_key: str, section_path: str, question: str,
                   user_answer: str, score: int, feedback: str) -> None:
    conn.execute(
        "INSERT INTO attempts (source_id, section_key, section_path, question, user_answer, score, feedback) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (source_id, section_key, section_path, question, user_answer, score, feedback),
    )


def mastery(conn: psycopg.Connection, project_id: int) -> dict[Section, float | None]:
    """Every current section of the project (from chunks) -> mean of its last 3 scores, or None if never asked."""
    return {Section(*row[:4]): row[4] for row in conn.execute(MASTERY_SQL, (project_id, LAST_N))}


def _weight(m: float | None) -> float:
    if m is None or m < 1.5:
        return 3
    return 2 if m < MASTERED else 0.5


def _label(s: Section) -> str:
    return f"{s.source} › {s.section_path}".lower()


def pick_section(conn: psycopg.Connection, project_id: int, scope: str | None,
                 rng: random.Random, chapter: str | None = None) -> Section | None:
    """Weighted pick favouring weak or unseen sections; scope matches "source › section path" by prefix, else
    substring, case-insensitive. `chapter` instead keeps the sections whose path is that chapter or lies under it."""
    scores = mastery(conn, project_id)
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
