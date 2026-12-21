import os

import psycopg
import pytest

from agents.wip.chat_topic_clustering import config, db

TEST_URL = os.environ.get("DATABASE_URL_TEST", "postgresql://postgres:postgres@localhost:5433/chat_topic_clustering_test")


@pytest.fixture
def conn():
    try:
        c = db.connect(TEST_URL)
    except psycopg.OperationalError:
        pytest.skip("needs Postgres: docker compose -f agents/wip/chat_topic_clustering/docker-compose.yml up -d")
    db.reset_schema(c)
    yield c
    c.close()


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    return tmp_path


@pytest.fixture
def connect():
    """Factory for the API: a fresh test-DB connection per call."""
    return lambda: db.connect(TEST_URL)
