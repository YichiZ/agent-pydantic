import psycopg
import pytest

from agents.book_study import db


def test_init_db_creates_tables(conn):
    db.init_db(conn)  # idempotent on top of the fixture's reset
    assert conn.execute("SELECT count(*) FROM chunks").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0
    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "INSERT INTO attempts (section_path, question, user_answer, score, feedback) VALUES ('1', 'q', 'a', 3, 'f')")
