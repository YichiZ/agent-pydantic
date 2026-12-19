import os
import uuid

import psycopg
import pytest

from agents.tutor import db

REST_URL = os.environ.get("TUTOR_REST_URL_TEST", "http://127.0.0.1:3434")  # docker-compose.yml's `rest`
JWT_SECRET = "tutor-test-jwt-secret-at-least-32-chars"  # = PGRST_JWT_SECRET in docker-compose.yml
TEST_URL = os.environ.get("DATABASE_URL_TEST", "postgresql://postgres:postgres@localhost:5434/book_study_test")

# The shapes Supabase already has: production code never creates these. Roles are cluster-wide, hence the guards.
AUTH_STUB = """
CREATE SCHEMA IF NOT EXISTS auth;
CREATE TABLE IF NOT EXISTS auth.users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text UNIQUE);
ALTER TABLE auth.users ADD COLUMN IF NOT EXISTS raw_app_meta_data jsonb NOT NULL DEFAULT '{}',
  ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS
  $$ SELECT (nullif(current_setting('request.jwt.claims', true), '')::jsonb->>'sub')::uuid $$;
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'anon') THEN CREATE ROLE anon NOLOGIN; END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticated') THEN CREATE ROLE authenticated NOLOGIN; END IF;
  -- PostgREST's login role (docker-compose.yml's `rest` service), as on Supabase
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticator') THEN
    CREATE ROLE authenticator LOGIN NOINHERIT PASSWORD 'authenticator';
  END IF;
END $$;
GRANT anon, authenticated TO authenticator;
"""


@pytest.fixture
def conn():
    if psycopg.conninfo.conninfo_to_dict(TEST_URL).get("host") not in ("localhost", "127.0.0.1"):
        pytest.fail("DATABASE_URL_TEST must point at localhost: the fixture truncates auth.users")
    try:
        c = db.connect(TEST_URL)
    except psycopg.OperationalError:
        pytest.skip("needs Postgres: docker compose -f agents/tutor/docker-compose.yml up -d")
    c.execute(AUTH_STUB)
    c.execute("TRUNCATE auth.users CASCADE")
    db.reset_schema(c)
    yield c
    c.close()


def project(conn, name: str = "Test", email: str = "a@test") -> uuid.UUID:
    """The user's project with this name, created on first use."""
    uid = user(conn, email)
    row = conn.execute("SELECT id FROM projects WHERE user_id = %s AND name = %s", (uid, name)).fetchone()
    return row[0] if row else db.create_project(conn, name, uid)


def source_id(conn) -> uuid.UUID:
    """Source "Book" in a@test's project "Test", created on first use; test helpers file their chunks under it."""
    return db.upsert_source(conn, project(conn), "Book", "pdf", "book.pdf")


def user(conn, email: str = "a@test") -> uuid.UUID:
    """An auth user with this email, created on first use."""
    return conn.execute("INSERT INTO auth.users (email) VALUES (%s) ON CONFLICT (email) DO UPDATE SET email = EXCLUDED.email "
                        "RETURNING id", (email,)).fetchone()[0]
