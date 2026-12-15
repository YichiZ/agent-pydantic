import asyncio
import os
import random
import re

import psycopg
import pytest

from agents.book_study import db

pytestmark = pytest.mark.e2e


@pytest.fixture
def book_conn():
    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("needs OPENAI_API_KEY (run with `uv run --env-file <main checkout>/.env ...`)")
    try:
        conn = db.connect()
    except psycopg.OperationalError:
        pytest.skip("needs Postgres: docker compose -f agents/book_study/docker-compose.yml up -d")
    try:
        empty = conn.execute("SELECT 1 FROM chunks LIMIT 1").fetchone() is None
    except psycopg.errors.UndefinedTable:
        empty = True
    if empty:
        conn.close()
        pytest.skip("needs an ingested book: run `python -m agents book_study ingest <pdf>`")
    yield conn
    conn.close()


def test_live_answer_cites_book(book_conn):
    from agents.book_study.agent import Deps, study_agent

    result = asyncio.run(study_agent().run("What is RAG?", deps=Deps(book_conn, random.Random(0))))
    assert re.search(r"\[[^\]]+, pp?\. \d+", result.output)
