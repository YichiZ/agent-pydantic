import os

import psycopg
import pytest

from agents.tutor import db

TEST_URL = os.environ.get("DATABASE_URL_TEST", "postgresql://postgres:postgres@localhost:5434/book_study_test")


@pytest.fixture
def conn():
    try:
        c = db.connect(TEST_URL)
    except psycopg.OperationalError:
        pytest.skip("needs Postgres: docker compose -f agents/tutor/docker-compose.yml up -d")
    # Tables from before the tutor schema, left in public by older test runs.
    c.execute("DROP TABLE IF EXISTS public.chunks, public.attempts, public.sources, public.projects")
    db.reset_schema(c)
    yield c
    c.close()


def source_id(conn) -> int:
    """Project "Test" with source "Book", created on first use; test helpers file their chunks under it."""
    conn.execute("INSERT INTO projects (name) VALUES ('Test') ON CONFLICT DO NOTHING")
    return db.upsert_source(conn, db.project_id(conn, "Test"), "Book", "pdf", "book.pdf")
