import random

import psycopg
import pytest

from agents.book_study import db
from agents.book_study.db import Hit, mastery, pick_section, record_attempt, rrf, search

def test_init_db_creates_tables(conn):
    db.init_db(conn)  # idempotent on top of the fixture's reset
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO attempts (section_path, question, user_answer, score, feedback) VALUES ('1', 'q', 'a', 3, 'f')")


# --- search ---


DIM = 1536


def unit(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def add(conn, section_path: str, text: str, vec: list[float], page: int = 1) -> None:
    conn.execute(
        "INSERT INTO chunks (node_path, section_path, chapter, ord, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, 0, %s, %s, %s, %s::vector)",
        (section_path, section_path, section_path.split(" › ")[0], page, page, text, vec),
    )


def test_rrf_prefers_items_in_both_lists():
    assert rrf([[1, 2], [3, 2]]) == [2, 1, 3]


def test_search_keyword_leg_finds_exact_term(conn):
    add(conn, "Ch1 › Basics", "Widgets are assembled from small gears.", unit(0), page=3)
    add(conn, "Ch2 › Tuning", "LoRA adapters fine-tune a frozen model cheaply.", unit(1), page=7)
    hits = search(conn, "LoRA", unit(2), k=1)
    assert hits == [Hit("Ch2 › Tuning", "Ch2 › Tuning", 7, 7, "LoRA adapters fine-tune a frozen model cheaply.")]


def test_search_vector_leg_works_with_stopword_query(conn):
    add(conn, "Ch1 › Basics", "Widgets are assembled from small gears.", unit(0))
    add(conn, "Ch2 › Tuning", "Gadgets hum quietly.", unit(1))
    assert [h.section_path for h in search(conn, "the", unit(1), k=1)] == ["Ch2 › Tuning"]


def test_search_section_prefix_filters(conn):
    add(conn, "Ch1 › Basics", "Gears turn widgets.", unit(0))
    add(conn, "Ch2 › Tuning", "Gears turn gadgets.", unit(1))
    add(conn, "Ch1_x › Odd", "Gears turn sprockets.", unit(2))
    hits = search(conn, "gears", unit(0), section_prefix="Ch2")
    assert [h.section_path for h in hits] == ["Ch2 › Tuning"]
    # `_` is literal, so "Ch1_" does not match "Ch1 ›".
    assert [h.section_path for h in search(conn, "gears", unit(0), section_prefix="Ch1_")] == ["Ch1_x › Odd"]


def test_search_empty_db_returns_empty(conn):
    assert search(conn, "anything", unit(0)) == []


# --- mastery ---


VEC = [0.0] * 1535 + [1.0]


def add_section(conn, section_path: str) -> None:
    conn.execute(
        "INSERT INTO chunks (node_path, section_path, chapter, ord, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, 0, 1, 1, 'Invented filler text.', %s::vector)",
        (section_path, section_path, section_path.split(" › ")[0], VEC),
    )


def attempt(conn, section_path: str, score: int) -> None:
    record_attempt(conn, section_path, "Q?", "A.", score, "ok")


def test_mastery_last_three_only(conn):
    add_section(conn, "Ch1 › Basics")
    for s in (0, 0, 2, 2, 1):  # oldest first; last three are 2, 2, 1
        attempt(conn, "Ch1 › Basics", s)
    assert mastery(conn) == {"Ch1 › Basics": pytest.approx(5 / 3)}


def test_unseen_is_none(conn):
    add_section(conn, "Ch1 › Basics")
    add_section(conn, "Ch2 › Tuning")
    attempt(conn, "Ch1 › Basics", 2)
    assert mastery(conn) == {"Ch1 › Basics": 2.0, "Ch2 › Tuning": None}


def test_orphan_attempts_hidden(conn):
    add_section(conn, "Ch1 › Basics")
    attempt(conn, "Gone › Old", 0)
    assert mastery(conn) == {"Ch1 › Basics": None}
    assert pick_section(conn, "Gone", random.Random(0)) is None


def test_record_attempt_rejects_bad_score(conn):
    with pytest.raises(ValueError):
        attempt(conn, "Ch1 › Basics", 3)


def test_pick_section_favours_weak(conn):
    add_section(conn, "Ch1 › Weak")
    add_section(conn, "Ch2 › Strong")
    attempt(conn, "Ch1 › Weak", 0)
    for _ in range(3):
        attempt(conn, "Ch2 › Strong", 2)
    rng = random.Random(42)
    picks = [pick_section(conn, None, rng) for _ in range(1000)]
    assert picks.count("Ch1 › Weak") > 700


def test_pick_section_respects_scope(conn):
    for p in ("Ch1 › Basics", "Ch1 › Gears", "Ch2 › Tuning", "Ch3 › Ch1 recap"):
        add_section(conn, p)
    rng = random.Random(0)
    # Prefix match wins, case-insensitive; "Ch3 › Ch1 recap" contains "ch1" but is not a prefix match.
    assert {pick_section(conn, "ch1", rng) for _ in range(200)} == {"Ch1 › Basics", "Ch1 › Gears"}
    # No prefix match: fall back to substring.
    assert {pick_section(conn, "TUNING", rng) for _ in range(20)} == {"Ch2 › Tuning"}
    # Empty scope = whole book.
    assert len({pick_section(conn, "", rng) for _ in range(400)}) == 4


def test_pick_section_unknown_scope_returns_none(conn):
    add_section(conn, "Ch1 › Basics")
    assert pick_section(conn, "Nonexistent", random.Random(0)) is None


def test_pick_section_empty_book_returns_none(conn):
    assert pick_section(conn, None, random.Random(0)) is None
