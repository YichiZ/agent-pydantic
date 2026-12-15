"""Database: config, schema and connection; hybrid search over chunks; per-section mastery and quiz picks.

Search fuses vector and full-text legs with reciprocal rank fusion. Mastery is the mean of the last 3 quiz scores.
"""

import os
import random
from dataclasses import dataclass

import numpy as np
import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5434/book_study")
EMBED_MODEL = "openai:text-embedding-3-small"
CHAT_MODEL = "openai-codex:gpt-6.1-terra"
EMBED_DIM = 1536  # text-embedding-3-small; must match vector(1536) in SCHEMA

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks (id serial PRIMARY KEY, node_path text NOT NULL, section_path text NOT NULL,
  chapter text NOT NULL, ord int NOT NULL, page_start int NOT NULL, page_end int NOT NULL, text text NOT NULL,
  embedding vector(1536) NOT NULL, tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS attempts (id serial PRIMARY KEY, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT now(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
-- No vector index: ~1,500 rows, an exact scan is fast.
"""


def connect(url: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(url or DATABASE_URL, autocommit=True)
    # register_vector needs the type to exist; a fresh database has no extension yet.
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def init_db(conn: psycopg.Connection) -> None:
    """Create missing tables; existing data is kept."""
    conn.execute(SCHEMA)


def reset_schema(conn: psycopg.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS chunks, attempts")
    init_db(conn)


# --- search ---


@dataclass(frozen=True)
class Hit:
    node_path: str
    section_path: str
    page_start: int
    page_end: int
    text: str


# The prefix arrives LIKE-escaped (backslash is LIKE's default escape); NULL means no filter.
_FILTER = "(%(prefix)s::text IS NULL OR section_path LIKE %(prefix)s || '%%')"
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


def search(conn: psycopg.Connection, query: str, query_vec: list[float], k: int = 6, n: int = 30,
           section_prefix: str | None = None) -> list[Hit]:
    params = {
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
        "SELECT id, node_path, section_path, page_start, page_end, text FROM chunks WHERE id = ANY(%s)", (ids,)
    ).fetchall()
    by_id = {row[0]: Hit(*row[1:]) for row in rows}
    return [by_id[id_] for id_ in ids]


# --- mastery ---


LAST_N = 3
MASTERED = 2.0

MASTERY_SQL = """
WITH ranked AS (
  SELECT section_path, score,
         row_number() OVER (PARTITION BY section_path ORDER BY asked_at DESC, id DESC) AS rn
  FROM attempts
)
SELECT s.section_path, avg(r.score)::float
FROM (SELECT DISTINCT section_path FROM chunks) s
LEFT JOIN ranked r ON r.section_path = s.section_path AND r.rn <= %s
GROUP BY s.section_path
"""


def record_attempt(
    conn: psycopg.Connection, section_path: str, question: str, user_answer: str, score: int, feedback: str
) -> None:
    if score not in (0, 1, 2):
        raise ValueError(f"score must be 0, 1 or 2, got {score!r}")
    conn.execute(
        "INSERT INTO attempts (section_path, question, user_answer, score, feedback) VALUES (%s, %s, %s, %s, %s)",
        (section_path, question, user_answer, score, feedback),
    )


def mastery(conn: psycopg.Connection) -> dict[str, float | None]:
    """Every current section (from chunks) -> mean of its last 3 scores, or None if never asked."""
    return dict(conn.execute(MASTERY_SQL, (LAST_N,)).fetchall())


def _weight(m: float | None) -> float:
    if m is None or m < 1.5:
        return 3
    return 2 if m < MASTERED else 0.5


def pick_section(conn: psycopg.Connection, scope: str | None, rng: random.Random) -> str | None:
    """Weighted pick favouring weak or unseen sections; scope matches by prefix, else substring."""
    scores = mastery(conn)
    candidates = sorted(scores)
    if scope:
        s = scope.lower()
        candidates = [p for p in candidates if p.lower().startswith(s)] or [p for p in candidates if s in p.lower()]
    if not candidates:
        return None
    return rng.choices(candidates, [_weight(scores[p]) for p in candidates])[0]
