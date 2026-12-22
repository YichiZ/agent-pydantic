"""The jobs table the viewer reads: one row per event, in Postgres schema healthcare_intake."""

import os
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from agents.intake.agent import Result
from agents.intake.models import Event

CONNECT_TIMEOUT_S = 5
# An agent call leaves the connection idle: keep it alive, and notice within a minute if it died.
KEEPALIVE = {'keepalives_idle': 30, 'keepalives_interval': 10, 'keepalives_count': 3}
TIMEOUTS = "SET statement_timeout = '15s'; SET lock_timeout = '5s'"  # the viewer is optional: never hang a run
DECISIONS = {'READY': 'ready', 'NEEDS REVIEW': 'needs_review', 'MISSING DOCUMENTS': 'missing_docs'}

# Row level security with no policy, and no grants: on Supabase only the owner's connection can read referrals.
SCHEMA = """
CREATE SCHEMA IF NOT EXISTS healthcare_intake;
CREATE TABLE IF NOT EXISTS healthcare_intake.jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  event_id text UNIQUE NOT NULL,
  event jsonb NOT NULL,
  pdf_path text NOT NULL,  -- absolute, on the machine that ran the agent
  pdf_sha256 text NOT NULL,  -- of the file that was read: another one at that path must not be shown
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'in_progress', 'completed', 'failed', 'cancelled')),
  decision text CHECK (decision IN ('ready', 'needs_review', 'missing_docs')),
  output_md text,
  error text,
  seconds double precision,
  cost_usd double precision,
  created_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  completed_at timestamptz);
ALTER TABLE healthcare_intake.jobs ENABLE ROW LEVEL SECURITY;
"""


class Unavailable(Exception):
    """The database can't be reached. The message is safe to show: it never holds the URL."""


def connect() -> psycopg.Connection:
    url = os.environ.get('DATABASE_URL')
    if not url:
        raise Unavailable('DATABASE_URL is not set')
    try:
        conn = psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S, **KEEPALIVE)
        conn.execute(TIMEOUTS)
        return conn
    except (psycopg.Error, ValueError) as e:  # its message can quote the URL, password included
        raise Unavailable(f"can't connect to DATABASE_URL ({type(e).__name__})") from None


def init_db(conn: psycopg.Connection) -> None:
    """Create the schema and table if missing; existing rows are kept."""
    if conn.execute("SELECT to_regclass('healthcare_intake.jobs')").fetchone()[0]:
        return  # the DDL would wait for anyone reading the table
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('healthcare_intake.init_db'))")  # parallel first runs
        conn.execute(SCHEMA)


def start_job(conn: psycopg.Connection, event: Event, pdf_path: str, pdf_sha256: str) -> UUID:
    """The event's job, in progress. Running an event again reuses its row and clears the last run's output."""
    return conn.execute("""
        INSERT INTO healthcare_intake.jobs (event_id, event, pdf_path, pdf_sha256, status, started_at)
        VALUES (%s, %s, %s, %s, 'in_progress', now())
        ON CONFLICT (event_id) DO UPDATE SET
          event = EXCLUDED.event, pdf_path = EXCLUDED.pdf_path, pdf_sha256 = EXCLUDED.pdf_sha256,
          status = EXCLUDED.status, started_at = EXCLUDED.started_at, completed_at = NULL, decision = NULL, output_md = NULL, error = NULL,
          seconds = NULL, cost_usd = NULL
        RETURNING id""", (event.event_id, Jsonb(event.model_dump(mode='json')), pdf_path, pdf_sha256)).fetchone()[0]


def complete_job(conn: psycopg.Connection, job_id: UUID, result: Result) -> bool:
    """True once written."""
    conn.execute("""
        UPDATE healthcare_intake.jobs SET status = 'completed', decision = %s, output_md = %s, seconds = %s,
          cost_usd = %s, completed_at = now() WHERE id = %s""",
                 (DECISIONS.get(result.outcome), result.markdown, result.seconds, result.cost_usd, job_id))
    return True


def fail_job(conn: psycopg.Connection, job_id: UUID, error: str) -> None:
    conn.execute("UPDATE healthcare_intake.jobs SET status = 'failed', error = %s, completed_at = now() WHERE id = %s",
                 (error, job_id))


def cancel_job(conn: psycopg.Connection, job_id: UUID) -> None:
    conn.execute("UPDATE healthcare_intake.jobs SET status = 'cancelled', completed_at = now() WHERE id = %s",
                 (job_id,))


def list_jobs(conn: psycopg.Connection) -> list[dict]:
    """Every job, newest received first, without its pages."""
    return conn.cursor(row_factory=dict_row).execute("""
        SELECT id, event_id, event - 'pages' AS event, status, decision, output_md, error
        FROM healthcare_intake.jobs ORDER BY (event->>'received_at')::timestamptz DESC, event_id""").fetchall()


def get_job(conn: psycopg.Connection, job_id: UUID) -> dict | None:
    return conn.cursor(row_factory=dict_row).execute(
        'SELECT * FROM healthcare_intake.jobs WHERE id = %s', (job_id,)).fetchone()
