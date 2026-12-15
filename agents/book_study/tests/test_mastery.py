import random

import pytest

from agents.book_study.mastery import mastery, pick_section, record_attempt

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
