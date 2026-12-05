"""Storage for the whole pipeline: raw event files under RAW_DIR, and Postgres (DATABASE_URL) with tenants, clients
and events. Holds the schema, the ingest write, the worker's claim and finish, and the agent's lookups.

Settings are read from the environment on each call, so a test can point one process at its own database and folder.
"""

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row

DEFAULT_URL = 'postgresql://processing:processing@localhost:5432/processing'
SEED_PATH = Path(__file__).resolve().parent / 'fixtures' / 'seed.json'
SOURCES = ('phone', 'gmail')
SOURCE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}')  # becomes a file name: no dots, slashes or spaces
WORKING_TIMEOUT_S = 3600  # a 'working' row older than this is taken to be a crashed run; matches visibility_timeout
STATUSES = ('new', 'working', 'done', 'unmatched', 'failed')
JOB_STATUSES = ('queued', 'running', 'succeeded', 'failed')

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS tenants (
    id text PRIMARY KEY,
    name text NOT NULL,
    telephone text
);
CREATE TABLE IF NOT EXISTS clients (
    id text PRIMARY KEY,
    tenant_id text NOT NULL REFERENCES tenants (id),
    name text NOT NULL,
    telephone text,
    email text
);
CREATE TABLE IF NOT EXISTS events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL,
    source_id text NOT NULL,
    raw_path text NOT NULL,
    tenant_id text REFERENCES tenants (id),
    client_id text REFERENCES clients (id),
    evidence text,
    status text NOT NULL DEFAULT 'new' CHECK (status IN ({', '.join(f"'{s}'" for s in STATUSES)})),
    attempts integer NOT NULL DEFAULT 0,
    error text,
    trace_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS events_tenant_id ON events (tenant_id);
CREATE INDEX IF NOT EXISTS events_status_created_at ON events (status, created_at);
CREATE TABLE IF NOT EXISTS jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id text NOT NULL,
    attempt integer NOT NULL,
    name text NOT NULL,
    event_id bigint REFERENCES events (id),
    status text NOT NULL CHECK (status IN ({', '.join(f"'{s}'" for s in JOB_STATUSES)})),
    error text,
    enqueued_at timestamptz,
    started_at timestamptz,
    finished_at timestamptz,
    UNIQUE (task_id, attempt)
);
CREATE INDEX IF NOT EXISTS jobs_event_id ON jobs (event_id);
CREATE INDEX IF NOT EXISTS jobs_status_enqueued_at ON jobs (status, enqueued_at);
"""


def url() -> str:
    return os.environ.get('DATABASE_URL', DEFAULT_URL)


def connect(dsn: str | None = None) -> psycopg.Connection[dict[str, Any]]:
    # ponytail: one connection per request or task; add psycopg_pool if connection setup shows up in latency
    return psycopg.connect(dsn or url(), autocommit=True, row_factory=dict_row)


def init(conn: psycopg.Connection) -> None:
    conn.execute(SCHEMA)


def seed(conn: psycopg.Connection, path: Path = SEED_PATH) -> None:
    data = json.loads(path.read_text())
    with conn.cursor() as cur:
        cur.executemany('INSERT INTO tenants (id, name, telephone) VALUES (%(id)s, %(name)s, %(telephone)s) '
                        'ON CONFLICT (id) DO NOTHING', data['tenants'])
        cur.executemany('INSERT INTO clients (id, tenant_id, name, telephone, email) '
                        'VALUES (%(id)s, %(tenant_id)s, %(name)s, %(telephone)s, %(email)s) '
                        'ON CONFLICT (id) DO NOTHING', data['clients'])


# Raw storage and the ingest write path.

def raw_dir() -> Path:
    return Path(os.environ.get('RAW_DIR', 'raw'))


def raw_key(source: str, source_id: str) -> str:
    """The raw file's path under RAW_DIR, `{source}/{source_id}.json`. Raises ValueError for an unsafe id."""
    if source not in SOURCES:
        raise ValueError(f'unknown source {source!r}')
    if not SOURCE_ID.fullmatch(source_id):
        raise ValueError(f'source_id {source_id!r} is not 1-128 letters, digits, _ or -')
    return f'{source}/{source_id}.json'


def read_raw(raw_path: str) -> str:
    return (raw_dir() / raw_path).read_text()


def store_event(conn: psycopg.Connection, source: str, source_id: str, body: bytes) -> int | None:
    """Write the raw file, then the `events` row. Returns the new row's id, or None if the event was already stored.
    Raises on any failure, so the caller answers non-2xx (or the poll retries) and the sender sends again."""
    key = raw_key(source, source_id)
    path = raw_dir() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as temporary:
        temporary.write(body)
    os.replace(temporary.name, path)  # atomic: a reader never sees half a file, and a retry overwrites it whole
    row = conn.execute('INSERT INTO events (source, source_id, raw_path) VALUES (%s, %s, %s) '
                       'ON CONFLICT (source, source_id) DO NOTHING RETURNING id', (source, source_id, key)).fetchone()
    return row['id'] if row else None


# The worker's progress on a row.

def claim(conn: psycopg.Connection, event_id: int) -> dict[str, Any] | None:
    """Take the row for this run, or None if another worker has it or it is finished."""
    return conn.execute(
        "UPDATE events SET status = 'working', started_at = now(), attempts = attempts + 1 "
        "WHERE id = %s AND (status = 'new' OR (status = 'working' AND started_at < now() - make_interval(secs => %s))) "
        'RETURNING id, source, source_id, raw_path, attempts', (event_id, WORKING_TIMEOUT_S)).fetchone()


def set_trace(conn: psycopg.Connection, event_id: int, trace_id: str | None) -> None:
    conn.execute('UPDATE events SET trace_id = %s WHERE id = %s', (trace_id, event_id))


def finish(conn: psycopg.Connection, event_id: int, tenant_id: str | None, client_id: str | None,
           evidence: str) -> None:
    conn.execute('UPDATE events SET tenant_id = %s, client_id = %s, evidence = %s, status = %s, finished_at = now() '
                 "WHERE id = %s AND status = 'working'",
                 (tenant_id, client_id, evidence, 'done' if tenant_id else 'unmatched', event_id))


# Jobs: one row per Celery task attempt, of any task. Celery keeps a task's id across retries and redeliveries,
# so a row is (task_id, attempt). enqueued_at is NULL for a task Beat started.

def job_queued(conn: psycopg.Connection, task_id: str, name: str, event_id: int | None) -> None:
    conn.execute("INSERT INTO jobs (task_id, attempt, name, event_id, status, enqueued_at) "
                 "VALUES (%s, 1, %s, %s, 'queued', now())", (task_id, name, event_id))


def job_started(conn: psycopg.Connection, task_id: str, attempt: int, name: str, event_id: int | None) -> None:
    """Running. Inserts the row for a retry or a Beat task; a redelivered attempt starts the same row again."""
    conn.execute("INSERT INTO jobs (task_id, attempt, name, event_id, status, started_at) "
                 "VALUES (%s, %s, %s, %s, 'running', now()) ON CONFLICT (task_id, attempt) "
                 "DO UPDATE SET status = 'running', started_at = now(), finished_at = NULL, error = NULL",
                 (task_id, attempt, name, event_id))


def job_finished(conn: psycopg.Connection, task_id: str, attempt: int, error: str | None) -> None:
    conn.execute('UPDATE jobs SET status = %s, error = %s, finished_at = now() WHERE task_id = %s AND attempt = %s',
                 ('failed' if error else 'succeeded', error, task_id, attempt))


def jobs_for(conn: psycopg.Connection, event_id: int) -> list[dict[str, Any]]:
    return conn.execute('SELECT * FROM jobs WHERE event_id = %s ORDER BY id', (event_id,)).fetchall()


# The agent's lookups.

CLIENT_COLUMNS = ('SELECT c.id AS client_id, c.tenant_id, c.name, c.telephone, c.email, t.name AS tenant_name '
                  'FROM clients c JOIN tenants t ON t.id = c.tenant_id ')


def find_clients(conn: psycopg.Connection, phone: str | None, email: str | None) -> list[dict[str, Any]]:
    """Clients with this phone (digits compared, so formatting does not matter) or this email (any case)."""
    return conn.execute(
        CLIENT_COLUMNS + "WHERE (%(phone)s <> '' AND regexp_replace(c.telephone, '\\D', '', 'g') = %(phone)s) "
        'OR lower(c.email) = lower(%(email)s) ORDER BY c.id LIMIT 20',
        {'phone': re.sub(r'\D', '', phone or ''), 'email': email}).fetchall()


def find_clients_by_name(conn: psycopg.Connection, name: str) -> list[dict[str, Any]]:
    """Clients whose own name, or whose tenant's business name, contains `name` (any case)."""
    return conn.execute(CLIENT_COLUMNS + 'WHERE c.name ILIKE %(p)s OR t.name ILIKE %(p)s ORDER BY c.id LIMIT 20',
                        {'p': f'%{name.strip()}%'}).fetchall() if name.strip() else []


def tenant_exists(conn: psycopg.Connection, tenant_id: str) -> bool:
    return conn.execute('SELECT 1 FROM tenants WHERE id = %s', (tenant_id,)).fetchone() is not None


def client_tenant(conn: psycopg.Connection, client_id: str) -> str | None:
    row = conn.execute('SELECT tenant_id FROM clients WHERE id = %s', (client_id,)).fetchone()
    return row['tenant_id'] if row else None


# The status page.

def list_events(conn: psycopg.Connection, limit: int = 200) -> list[dict[str, Any]]:
    return conn.execute('SELECT * FROM events ORDER BY created_at DESC, id DESC LIMIT %s', (limit,)).fetchall()


def status_counts(conn: psycopg.Connection) -> dict[str, int]:
    return {row['status']: row['n'] for row in conn.execute('SELECT status, count(*) AS n FROM events GROUP BY status')}


def get_event(conn: psycopg.Connection, event_id: int) -> dict[str, Any] | None:
    return conn.execute('SELECT * FROM events WHERE id = %s', (event_id,)).fetchone()


if __name__ == '__main__':  # python -m agents.processing.db: create the tables and load the seed tenants and clients
    with connect() as connection:
        init(connection)
        seed(connection)
    print(f'schema and seed loaded into {url()}')
