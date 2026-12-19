import asyncio
import os
import random
import re

import psycopg
import pytest

from agents.tutor import db

pytestmark = pytest.mark.e2e

# Its own URL, never the shared DATABASE_URL: point it at a database with an ingested PDF.
E2E_URL = os.environ.get("TUTOR_E2E_DATABASE_URL")


@pytest.fixture
def book():
    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("needs OPENAI_API_KEY (run with `uv run --env-file <main checkout>/.env ...`)")
    if not E2E_URL:
        pytest.skip("needs TUTOR_E2E_DATABASE_URL: a database with an ingested PDF")
    if not os.environ.get("TUTOR_EVAL_USER"):
        pytest.skip("needs TUTOR_EVAL_USER: the email of an auth user in that database, who owns the project")
    try:
        conn = db.connect(E2E_URL)
    except psycopg.OperationalError:
        pytest.skip("cannot reach TUTOR_E2E_DATABASE_URL")
    db.init_db(conn)
    try:
        pid = db.project_id(conn, os.environ.get("TUTOR_E2E_PROJECT"), db.user_id_for(conn, os.environ["TUTOR_EVAL_USER"]))
    except ValueError:  # no such user or project
        pid = None
    if pid is None or conn.execute("SELECT 1 FROM chunks c JOIN sources s ON s.id = c.source_id "
                                   "WHERE s.project_id = %s AND s.kind = 'pdf' LIMIT 1", (pid,)).fetchone() is None:
        conn.close()
        pytest.skip("needs an ingested PDF: run `python -m agents tutor ingest --project P --user EMAIL --source NAME PATH` "
                    "(set TUTOR_E2E_PROJECT when there are several projects)")
    yield conn, pid
    conn.close()


def test_live_answer_cites_book(book):
    from agents.tutor.agent import Deps, study_agent

    conn, pid = book
    uid = db.user_id_for(conn, os.environ["TUTOR_EVAL_USER"])
    result = asyncio.run(study_agent().run("What is RAG?", deps=Deps(db.local(conn), random.Random(0), pid, uid)))
    assert re.search(r"\[[^\]]+, pp?\. \d+", result.output)
