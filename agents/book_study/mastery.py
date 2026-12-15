"""Per-section mastery (mean of the last 3 quiz scores) and weighted quiz-section picks."""

import random

import psycopg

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
