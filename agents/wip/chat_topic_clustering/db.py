import shutil
from pathlib import Path

import psycopg
from pgvector.psycopg import register_vector

from agents.wip.chat_topic_clustering import config

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(url: str | None = None) -> psycopg.Connection:
    conn = psycopg.connect(url or config.DATABASE_URL, autocommit=True)
    # register_vector needs the type to exist; a fresh database has no extension yet.
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def init_db(conn: psycopg.Connection) -> None:
    """Create missing tables; existing data is kept."""
    conn.execute(SCHEMA.read_text())


def reset_schema(conn: psycopg.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS jobs, conversations, clusters")
    init_db(conn)


def reset_db(conn: psycopg.Connection) -> None:
    """Drop all rows and the transcripts they mirror; data/raw (downloads) is kept."""
    reset_schema(conn)
    shutil.rmtree(config.DATA_DIR / "conversations", ignore_errors=True)
