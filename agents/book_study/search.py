"""Hybrid search: vector and full-text legs over chunks, fused with reciprocal rank fusion."""

from dataclasses import dataclass

import numpy as np
import psycopg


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
