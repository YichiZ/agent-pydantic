"""Database: config, schema, migration and connection; projects and sources; quiz picks. The queries a chat runs are
Postgres functions (functions.sql) called through store.Store; the helpers here wrap them for the CLI and tests.
"""

import os
import random
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter

from agents.tutor.store import BUSY, LAST_N, Busy, Chat, Claim, Hit, Section, local  # noqa: F401 (re-exported)

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL")  # no default: it names the shared Supabase database
NO_DATABASE_URL = "DATABASE_URL is not set: put the Supabase session pooler URL (port 5432) in the main checkout's .env"
EMBED_MODEL = "openai:text-embedding-3-small"
CHAT_MODEL = os.environ.get("TUTOR_CHAT_MODEL", "openai-codex:gpt-6.1-terra")

SCHEMA = """
-- A project with no owner is a starter template (template_slug set); users get copies of it (§4.6). projects_owner,
-- which says so, is added by migrate once the one-time data migration has run (DATA_MIGRATION).
CREATE TABLE IF NOT EXISTS projects (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid DEFAULT auth.uid() REFERENCES auth.users ON DELETE CASCADE, name text NOT NULL,
  template_slug text, template_id uuid REFERENCES projects ON DELETE SET NULL,
  starter_prompts jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(starter_prompts) = 'array'),
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS sources (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, name text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('pdf', 'web')), origin text NOT NULL,
  template_source_id uuid REFERENCES sources ON DELETE SET NULL,  -- set: a starter row copied from a template
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),
  byte_size bigint NOT NULL DEFAULT 0, db_bytes bigint NOT NULL DEFAULT 0,
  version int NOT NULL DEFAULT 1,  -- which chunks search uses
  job_started_at timestamptz, hidden_at timestamptz,
  meta jsonb NOT NULL DEFAULT '{}',  -- {collection, sort_order, passages (chunks of the current version), ...}
  ingested_at timestamptz NOT NULL DEFAULT now(), created_at timestamptz NOT NULL DEFAULT now());
CREATE UNIQUE INDEX IF NOT EXISTS sources_project_name ON sources (project_id, lower(name));
CREATE TABLE IF NOT EXISTS chunks (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, version int NOT NULL DEFAULT 1, ord int NOT NULL,
  section_key text NOT NULL, url text,
  node_path text NOT NULL, section_path text NOT NULL, chapter text NOT NULL, page_start int, page_end int,
  text text NOT NULL, embedding vector(1536) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
-- chunks_source_ver_ord is made by MIGRATION: on an old database `version` doesn't exist yet here.
-- No vector index: a project is a few thousand rows, an exact scan is fast.
CREATE TABLE IF NOT EXISTS chats (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, title text NOT NULL,
  history jsonb NOT NULL DEFAULT '[]', created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  busy_until timestamptz,  -- a turn is answering until then (claim_chat); NULL or past: free
  turn_state jsonb NOT NULL DEFAULT '{}',  -- {mode, suggestions, quiz_section, hint_used, question_ord}, saved each turn
  kind text NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'learn')),  -- Learn sessions (step 4) are chats too
  learn_source_id uuid REFERENCES sources ON DELETE CASCADE, learn jsonb,
  CONSTRAINT chats_learn CHECK ((kind = 'learn') = (learn_source_id IS NOT NULL)));
CREATE TABLE IF NOT EXISTS attempts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  chat_id uuid REFERENCES chats ON DELETE SET NULL,  -- null for CLI attempts
  source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, section_key text NOT NULL, section_path text NOT NULL,
  asked_at timestamptz NOT NULL DEFAULT clock_timestamp(), question text NOT NULL, user_answer text NOT NULL,
  score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
-- One row per turn (later also project creation), visit, seeding, legacy mark (may Start from AI Engineering) or
-- deletion request: the site-wide daily cap counts today's 'turn' rows, the monthly allowances this month's counted ones. user_id has no foreign key, so rows survive account deletion; they hold no content. Browser has
-- no access.
CREATE TABLE IF NOT EXISTS activity_log (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, user_id uuid NOT NULL,
  kind text NOT NULL CHECK (kind IN ('turn', 'project', 'visit', 'seed', 'delete_request', 'legacy')),
  counted boolean NOT NULL DEFAULT false,  -- uses a monthly allowance
  outcome text NOT NULL DEFAULT 'ok' CHECK (outcome IN ('pending', 'ok', 'failed', 'limit')),
  chat_id uuid, created_at timestamptz NOT NULL DEFAULT now(),
  meta jsonb NOT NULL DEFAULT '{}');  -- turns: {via, button, mode, latency_ms, input_tokens, output_tokens}
-- People asking for an account (join_waitlist); a row goes once its owner has opened the app. No browser access.
CREATE TABLE IF NOT EXISTS waitlist (email text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());
"""

# DDL that locks tables (ACCESS EXCLUSIVE): run only by `tutor migrate`, never on every CLI start or by the server.
MIGRATION = """
-- An attempts table from before per-user quizzes lacks these; live Supabase had it empty, so NOT NULL is safe.
ALTER TABLE attempts ADD COLUMN IF NOT EXISTS user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE;
ALTER TABLE attempts ADD COLUMN IF NOT EXISTS chat_id uuid;
ALTER TABLE chats ADD COLUMN IF NOT EXISTS busy_until timestamptz;
ALTER TABLE chats ADD COLUMN IF NOT EXISTS turn_state jsonb NOT NULL DEFAULT '{}';
DROP TABLE IF EXISTS usage;  -- the daily cap now counts today's activity_log 'turn' rows
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname = 'attempts_chat_id_fkey'
                 AND conrelid = 'attempts'::regclass) THEN
    ALTER TABLE attempts ADD CONSTRAINT attempts_chat_id_fkey FOREIGN KEY (chat_id) REFERENCES chats ON DELETE SET NULL;
  END IF;
END $$;
-- Per-user projects (§4.2 A, B). Sources that exist before this are indexed, so they start 'ready'; later ones
-- default to 'pending'.
ALTER TABLE projects ADD COLUMN IF NOT EXISTS user_id uuid DEFAULT auth.uid() REFERENCES auth.users ON DELETE CASCADE,
  ADD COLUMN IF NOT EXISTS template_slug text,
  ADD COLUMN IF NOT EXISTS template_id uuid REFERENCES projects ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS starter_prompts jsonb NOT NULL DEFAULT '[]'
    CHECK (jsonb_typeof(starter_prompts) = 'array');
ALTER TABLE projects DROP CONSTRAINT IF EXISTS projects_name_key;  -- names repeat now: one per user
ALTER TABLE sources ADD COLUMN IF NOT EXISTS template_source_id uuid REFERENCES sources ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'ready'
    CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),
  ADD COLUMN IF NOT EXISTS byte_size bigint NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS db_bytes bigint NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS version int NOT NULL DEFAULT 1,
  ADD COLUMN IF NOT EXISTS job_started_at timestamptz,
  ADD COLUMN IF NOT EXISTS hidden_at timestamptz,
  ADD COLUMN IF NOT EXISTS meta jsonb NOT NULL DEFAULT '{}';
ALTER TABLE sources ALTER COLUMN status SET DEFAULT 'pending';
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS version int NOT NULL DEFAULT 1;
DROP INDEX IF EXISTS chunks_source_ord;  -- versions of one source would collide on it
CREATE UNIQUE INDEX IF NOT EXISTS chunks_source_ver_ord ON chunks (source_id, version, ord);
ALTER TABLE chats ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'learn')),
  ADD COLUMN IF NOT EXISTS learn_source_id uuid REFERENCES sources ON DELETE CASCADE,
  ADD COLUMN IF NOT EXISTS learn jsonb;
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname = 'chats_learn' AND conrelid = 'chats'::regclass) THEN
    ALTER TABLE chats ADD CONSTRAINT chats_learn CHECK ((kind = 'learn') = (learn_source_id IS NOT NULL));
  END IF;
END $$;
-- Step 3: the browser lists sources by when they were added (ingested_at moves on a re-ingest); the legacy mark.
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'sources'::regclass AND attname = 'created_at'
                 AND NOT attisdropped) THEN
    ALTER TABLE sources ADD COLUMN created_at timestamptz NOT NULL DEFAULT now();
    UPDATE sources SET created_at = ingested_at;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_constraint WHERE conname = 'activity_log_kind_check'
                 AND conrelid = 'activity_log'::regclass AND pg_get_constraintdef(oid) LIKE '%legacy%') THEN
    ALTER TABLE activity_log DROP CONSTRAINT IF EXISTS activity_log_kind_check,
      ADD CONSTRAINT activity_log_kind_check
        CHECK (kind IN ('turn', 'project', 'visit', 'seed', 'delete_request', 'legacy'));
  END IF;
END $$;
-- The browser's transcript: user prompts and assistant text from ModelMessagesTypeAdapter JSON, in order.
-- security_invoker, so the caller's RLS on chats applies.
CREATE OR REPLACE VIEW chat_messages WITH (security_invoker = true) AS
SELECT c.id AS chat_id, row_number() OVER (PARTITION BY c.id ORDER BY m.i, p.j) AS ord,
       CASE m.msg->>'kind' WHEN 'request' THEN 'user' ELSE 'assistant' END AS role, p.part->>'content' AS text
FROM chats c, jsonb_array_elements(c.history) WITH ORDINALITY m(msg, i),
     jsonb_array_elements(m.msg->'parts') WITH ORDINALITY p(part, j)
WHERE ((m.msg->>'kind' = 'request' AND p.part->>'part_kind' = 'user-prompt')
    OR (m.msg->>'kind' = 'response' AND p.part->>'part_kind' = 'text'))
  AND jsonb_typeof(p.part->'content') = 'string';
-- Step 5: the browser's own sources (§4.5, §5.1). A trigger, not the insert policy, checks the limits: functions.sql
-- drops every function on each run, and a policy would pin the one it calls. Trigger functions it leaves alone.
-- For a browser insert: the caller's own project, the limits (can_add_source, which raises the reason), a name made
-- unique in the project ("paper (2).pdf"), and origin set to the Storage path {uid}/{id}.pdf, so nothing the browser
-- sends picks a path. A link (step 6) keeps its URL as origin, https only, no user name or password, at most 2,048
-- characters, and declares no file size (its snapshot's is set when it's fetched). Its snapshot's Storage path is
-- the rule {uid}/{id}.md, never stored. A rename is trimmed and checked. The agent and the CLI insert as the owner:
-- not checked here.
CREATE OR REPLACE FUNCTION source_from_browser() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid(); base text; n int := 1;
BEGIN
  NEW.name := btrim(NEW.name);
  IF NEW.name = '' OR char_length(NEW.name) > 200 THEN
    RAISE EXCEPTION 'A source name must be 1 to 200 characters.' USING ERRCODE = 'check_violation';
  END IF;
  IF TG_OP = 'UPDATE' THEN RETURN NEW; END IF;
  IF uid IS NULL OR NOT EXISTS (SELECT FROM projects p WHERE p.id = NEW.project_id AND p.user_id = uid) THEN
    RAISE EXCEPTION 'not one of your projects' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NEW.kind = 'web' THEN
    NEW.origin := btrim(NEW.origin);
    NEW.byte_size := 0;
    IF char_length(NEW.origin) > 2048 OR NEW.origin !~ '^https://[^/?#@[:space:]]+([/?#][^[:space:]]*)?$' THEN
      RAISE EXCEPTION 'Only https:// links can be added.' USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  PERFORM can_add_source(uid, NEW.byte_size);
  base := NEW.name;
  WHILE EXISTS (SELECT FROM sources s WHERE s.project_id = NEW.project_id AND lower(s.name) = lower(NEW.name)) LOOP
    n := n + 1;
    NEW.name := regexp_replace(base, '(\\.[^.]*)?$', ' (' || n || ')\\1');
  END LOOP;
  IF NEW.kind = 'pdf' THEN NEW.origin := uid || '/' || NEW.id || '.pdf'; END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS sources_from_browser ON sources;
CREATE TRIGGER sources_from_browser BEFORE INSERT OR UPDATE OF name ON sources
  FOR EACH ROW WHEN (current_user = 'authenticated') EXECUTE FUNCTION source_from_browser();
-- Deleting one of the user's own indexed sources (on every path) drops the project prompts made from it (§5.6), so
-- they can't ask about it: a user project falls back to the 3 general starters until its next index writes new ones,
-- a starter project to its template's prompts. Prompts need a model call, which a delete never makes.
CREATE OR REPLACE FUNCTION source_deleted() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
BEGIN
  UPDATE projects p SET starter_prompts = coalesce((SELECT t.starter_prompts FROM projects t
                                                    WHERE t.id = p.template_id), '[]')
  WHERE p.id = OLD.project_id AND p.user_id IS NOT NULL;
  RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS sources_deleted ON sources;
CREATE TRIGGER sources_deleted AFTER DELETE ON sources FOR EACH ROW
  WHEN (OLD.template_source_id IS NULL AND (OLD.status = 'ready' OR OLD.meta ? 'indexed_at'))
  EXECUTE FUNCTION source_deleted();
"""

# Browser access (role `authenticated`, via PostgREST). The agent connects as the owner and bypasses RLS.
# Revoke first so a re-run leaves exactly these grants (a column grant does not narrow an old table grant).
RLS = """
REVOKE ALL ON ALL TABLES IN SCHEMA tutor FROM anon, authenticated;
GRANT USAGE ON SCHEMA tutor TO authenticated, anon;  -- anon: only to call join_waitlist
ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chats ENABLE ROW LEVEL SECURITY;
ALTER TABLE attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE activity_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE waitlist ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON chat_messages TO authenticated;
-- Sources of own projects, read-only (uploads come in step 5); version, job lease and ingested_at stay the server's.
-- Column grants: the browser must name its columns (PostgREST select=* is refused).
GRANT SELECT (id, project_id, name, kind, origin, status, byte_size, db_bytes, hidden_at, meta, template_source_id,
              created_at) ON sources TO authenticated;
DROP POLICY IF EXISTS sources_select ON sources;
CREATE POLICY sources_select ON sources FOR SELECT TO authenticated
  USING (EXISTS (SELECT FROM projects p WHERE p.id = sources.project_id AND p.user_id = auth.uid()));
-- Own projects only; templates (no owner) never show. No INSERT: projects come from the starter functions (and later
-- create_project), which check allowances.
GRANT SELECT, DELETE, UPDATE (name) ON projects TO authenticated;
GRANT SELECT, INSERT, DELETE, UPDATE (title) ON chats TO authenticated;
GRANT SELECT ON attempts TO authenticated;
DROP POLICY IF EXISTS projects_read ON projects;  -- before per-user projects: every row
DROP POLICY IF EXISTS projects_select ON projects;
CREATE POLICY projects_select ON projects FOR SELECT TO authenticated USING (user_id = auth.uid());
DROP POLICY IF EXISTS projects_update ON projects;
CREATE POLICY projects_update ON projects FOR UPDATE TO authenticated
  USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
DROP POLICY IF EXISTS projects_delete ON projects;
CREATE POLICY projects_delete ON projects FOR DELETE TO authenticated USING (user_id = auth.uid());
DROP POLICY IF EXISTS chats_select ON chats;
CREATE POLICY chats_select ON chats FOR SELECT TO authenticated USING (user_id = auth.uid());
-- A plain chat, empty, in one of the caller's own projects; history, turn state and Learn are the server's to write.
DROP POLICY IF EXISTS chats_insert ON chats;
CREATE POLICY chats_insert ON chats FOR INSERT TO authenticated
  WITH CHECK (user_id = auth.uid() AND history = '[]' AND turn_state = '{}' AND kind = 'chat' AND learn IS NULL
              AND EXISTS (SELECT FROM projects p WHERE p.id = chats.project_id AND p.user_id = auth.uid()));
DROP POLICY IF EXISTS chats_update ON chats;
CREATE POLICY chats_update ON chats FOR UPDATE TO authenticated
  USING (user_id = auth.uid()) WITH CHECK (user_id = auth.uid());
DROP POLICY IF EXISTS chats_delete ON chats;
CREATE POLICY chats_delete ON chats FOR DELETE TO authenticated USING (user_id = auth.uid());
DROP POLICY IF EXISTS attempts_select ON attempts;
CREATE POLICY attempts_select ON attempts FOR SELECT TO authenticated USING (user_id = auth.uid());
-- Step 5: the user's own PDFs (and links, step 6) in their own projects. Insert names five columns (status, path, sizes in the database
-- and the lease are the server's); the trigger above checks limits and sets the path. Starter rows are hidden with
-- hide_source, never renamed or deleted.
GRANT INSERT (project_id, name, kind, origin, byte_size), UPDATE (name), DELETE ON sources TO authenticated;
DROP POLICY IF EXISTS sources_insert ON sources;
CREATE POLICY sources_insert ON sources FOR INSERT TO authenticated
  WITH CHECK (kind IN ('pdf', 'web') AND status = 'pending' AND template_source_id IS NULL
              AND EXISTS (SELECT FROM projects p WHERE p.id = sources.project_id AND p.user_id = auth.uid()));
DROP POLICY IF EXISTS sources_update ON sources;
CREATE POLICY sources_update ON sources FOR UPDATE TO authenticated
  USING (template_source_id IS NULL
         AND EXISTS (SELECT FROM projects p WHERE p.id = sources.project_id AND p.user_id = auth.uid()))
  WITH CHECK (template_source_id IS NULL
              AND EXISTS (SELECT FROM projects p WHERE p.id = sources.project_id AND p.user_id = auth.uid()));
DROP POLICY IF EXISTS sources_delete ON sources;
CREATE POLICY sources_delete ON sources FOR DELETE TO authenticated
  USING (template_source_id IS NULL
         AND EXISTS (SELECT FROM projects p WHERE p.id = sources.project_id AND p.user_id = auth.uid()));
"""

# Step 5: the private `kb-files` bucket and its policies (§4.4), applied by migrate where Supabase Storage exists
# (production; tests stub it). Files live at {uid}/{source_id}.pdf. The browser may upload only to the path of one of
# its own pending PDF sources, and read or delete only under its own folder. If the migrating role may not change
# storage.objects, migrate warns and goes on; then run this block in the Supabase SQL editor.
STORAGE = """
DO $$ BEGIN
  IF to_regclass('storage.objects') IS NULL THEN RETURN; END IF;
  INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
  VALUES ('kb-files', 'kb-files', false, 25 * 1024 * 1024, '{application/pdf,text/markdown}')
  ON CONFLICT (id) DO UPDATE SET public = false, file_size_limit = EXCLUDED.file_size_limit,
                                 allowed_mime_types = EXCLUDED.allowed_mime_types;
  DROP POLICY IF EXISTS kb_user_insert ON storage.objects;
  CREATE POLICY kb_user_insert ON storage.objects FOR INSERT TO authenticated
    WITH CHECK (
      bucket_id = 'kb-files'
      AND (storage.foldername(storage.objects.name))[1] = (SELECT auth.uid()::text)
      AND EXISTS (SELECT FROM tutor.sources s JOIN tutor.projects p ON p.id = s.project_id
                  WHERE p.user_id = auth.uid() AND s.status = 'pending' AND s.kind = 'pdf'
                    AND s.template_source_id IS NULL
                    AND storage.objects.name = auth.uid() || '/' || s.id || '.pdf'));
  DROP POLICY IF EXISTS kb_user_select ON storage.objects;
  CREATE POLICY kb_user_select ON storage.objects FOR SELECT TO authenticated
    USING (bucket_id = 'kb-files' AND (storage.foldername(name))[1] = (SELECT auth.uid()::text));
  DROP POLICY IF EXISTS kb_user_delete ON storage.objects;
  CREATE POLICY kb_user_delete ON storage.objects FOR DELETE TO authenticated
    USING (bucket_id = 'kb-files' AND (storage.foldername(name))[1] = (SELECT auth.uid()::text));
EXCEPTION WHEN insufficient_privilege THEN
  RAISE WARNING 'kb-files bucket and policies not applied (%): run db.STORAGE in the Supabase SQL editor', SQLERRM;
END $$;
"""

# The one-time move to per-user projects (§4.6 "Existing users", L7), run by migrate after FUNCTIONS_SQL (it calls
# copy_template), in the same transaction. Guarded by the projects_owner check it adds last: once that exists it does
# nothing, so a fresh database (no data) passes through it once and is done. Any surprise raises, which rolls the
# whole migrate back.
DATA_MIGRATION = """
DO $$
DECLARE
  counts text := 'SELECT coalesce(jsonb_object_agg(u.id, jsonb_build_array(
    (SELECT count(*) FROM chats c WHERE c.user_id = u.id), (SELECT count(*) FROM attempts a WHERE a.user_id = u.id))),
    ''{}'') FROM auth.users u';
  before jsonb; after jsonb; hi uuid; lesson record; new_sid uuid; usr record; tpl record; pid uuid; orphans text;
BEGIN
  IF EXISTS (SELECT FROM pg_constraint WHERE conname = 'projects_owner' AND conrelid = 'projects'::regclass) THEN
    RETURN;
  END IF;
  EXECUTE counts INTO before;
  -- 1. Today's two shared projects become the starter templates.
  UPDATE projects SET template_slug = 'agentic-system-design' WHERE name = 'Agentic system design' AND user_id IS NULL;
  UPDATE projects SET template_slug = 'ai-engineering' WHERE name = 'AI engineering' AND user_id IS NULL;
  SELECT string_agg(name, ', ') INTO orphans FROM projects WHERE user_id IS NULL AND template_slug IS NULL;
  IF orphans IS NOT NULL THEN RAISE EXCEPTION 'projects with no owner that are not templates: %', orphans; END IF;
  -- 2. Hello Interview becomes one source per lesson (section_key, the lesson URL), named by the lesson title, in
  --    course order (by the URL's last segment; one not listed goes after, in ingest order); passages and quiz
  --    history move by section_key.
  SELECT s.id INTO hi FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE p.template_slug = 'agentic-system-design' AND s.name = 'Hello Interview';
  IF hi IS NOT NULL THEN
    FOR lesson IN
      SELECT c.section_key, (array_agg(c.chapter ORDER BY c.ord))[1] AS title,
             row_number() OVER (ORDER BY array_position('{introduction,delivery,llm-fundamentals,
                                  context-engineering,rag,agents-and-harnesses,evals,code-review-bot,support-agent,
                                  incident-investigation-agent,personal-assistant}'::text[],
                                  regexp_replace(rtrim(c.section_key, '/'), '^.*/', '')), min(c.ord)) AS n
      FROM chunks c WHERE c.source_id = hi GROUP BY c.section_key
    LOOP
      INSERT INTO sources (project_id, name, kind, origin, status, meta)
      SELECT s.project_id, lesson.title, 'web', lesson.section_key, 'ready',
             jsonb_build_object('collection', 'Hello Interview', 'sort_order', lesson.n)
      FROM sources s WHERE s.id = hi RETURNING id INTO new_sid;
      UPDATE chunks SET source_id = new_sid WHERE source_id = hi AND section_key = lesson.section_key;
      UPDATE attempts SET source_id = new_sid WHERE source_id = hi AND section_key = lesson.section_key;
    END LOOP;
    IF EXISTS (SELECT FROM attempts WHERE source_id = hi) THEN
      RAISE EXCEPTION 'quiz history on Hello Interview sections with no passages; deleting the source would lose it';
    END IF;
    DELETE FROM sources WHERE id = hi;
  END IF;
  UPDATE sources s SET meta = s.meta || '{"collection": "AI Engineering", "sort_order": 1}'
  FROM projects p WHERE p.id = s.project_id AND p.template_slug = 'ai-engineering' AND s.name = 'AI Engineering';
  -- 3. Everyone starts seeded, with a full 45 days.
  INSERT INTO activity_log (user_id, kind) SELECT u.id, k.kind FROM auth.users u, (VALUES ('seed'), ('visit')) k(kind);
  -- 4. Every user gets their own copy of both templates, with their chats and quiz history moved into it.
  FOR usr IN SELECT id FROM auth.users ORDER BY id LOOP
    FOR tpl IN SELECT id, template_slug FROM projects WHERE template_slug IS NOT NULL ORDER BY template_slug LOOP
      pid := copy_template(usr.id, tpl.template_slug);
      UPDATE chats SET project_id = pid WHERE user_id = usr.id AND project_id = tpl.id;
      UPDATE attempts a SET source_id = s.id FROM sources s
      WHERE s.project_id = pid AND s.template_source_id = a.source_id AND a.user_id = usr.id;
    END LOOP;
  END LOOP;
  IF EXISTS (SELECT FROM chats c JOIN projects p ON p.id = c.project_id WHERE p.user_id IS NULL)
     OR EXISTS (SELECT FROM attempts a JOIN sources s ON s.id = a.source_id JOIN projects p ON p.id = s.project_id
                WHERE p.user_id IS NULL) THEN
    RAISE EXCEPTION 'chats or quiz history left in a template';
  END IF;
  EXECUTE counts INTO after;
  IF after IS DISTINCT FROM before THEN
    RAISE EXCEPTION 'per-user chat and attempt counts changed: % -> %', before, after;
  END IF;
  -- 5. Only templates have no owner.
  ALTER TABLE projects ADD CONSTRAINT projects_owner CHECK ((user_id IS NULL) = (template_slug IS NOT NULL));
END $$;
"""

# Step 3's backfills, run by migrate after DATA_MIGRATION (the legacy step reads the copies it made), every time; each
# statement is guarded so a re-run changes nothing.
STARTER_DATA = """
-- meta.passages: the chunk count of each source's current version (copy_template and ingest keep it after this).
UPDATE sources s SET meta = s.meta || jsonb_build_object('passages', n.passages)
FROM (SELECT s2.id, (SELECT count(*) FROM chunks c WHERE c.source_id = s2.id AND c.version = s2.version) AS passages
      FROM sources s2) n
WHERE n.id = s.id AND s.meta->'passages' IS DISTINCT FROM to_jsonb(n.passages);
-- Project starter prompts (§3.6.1), on the templates and every copy of them that has none.
UPDATE projects p SET starter_prompts = x.prompts
FROM (VALUES ('agentic-system-design', '["Walk me through the delivery framework",
                "How should an agent recover from a failing tool?"]'::jsonb),
             ('ai-engineering', '["When should I fine-tune instead of prompting?",
                "How do I evaluate open-ended model outputs?"]'::jsonb)) x(slug, prompts)
WHERE p.template_slug = x.slug AND p.starter_prompts = '[]';
UPDATE projects p SET starter_prompts = t.starter_prompts FROM projects t
WHERE p.template_id = t.id AND p.starter_prompts = '[]' AND t.starter_prompts <> '[]';
-- Legacy users (may Start from AI Engineering, §3.1 Flow C): whoever owns a copy of it, which only step 2's data
-- migration made; one row each.
INSERT INTO activity_log (user_id, kind)
SELECT DISTINCT p.user_id, 'legacy' FROM projects p JOIN projects t ON t.id = p.template_id
WHERE t.template_slug = 'ai-engineering'
  AND NOT EXISTS (SELECT FROM activity_log a WHERE a.user_id = p.user_id AND a.kind = 'legacy');
"""

# Every agent shares one Postgres database, each in its own schema. Supabase installs extensions in schema
# `extensions`; plain Postgres puts them in `public`. A schema on the search_path that does not exist is ignored.
SCHEMA_NAME = "tutor"
_SEARCH_PATH = f"{SCHEMA_NAME}, extensions, public"

# evals.py's default --project.
DEFAULT_EVAL_PROJECT = "AI engineering"


def _ensure_vector(conn: psycopg.Connection) -> None:
    """Create the vector extension only if no schema has it: in `extensions` when that schema exists, else `public`."""
    if conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone():
        return
    has_ext_schema = conn.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'extensions'").fetchone()
    conn.execute(f"CREATE EXTENSION vector SCHEMA {'extensions' if has_ext_schema else 'public'}")


CONNECT_TIMEOUT_S = 10


class MissingDatabaseURL(RuntimeError):
    pass


def connect(url: str | None = None) -> psycopg.Connection:
    url = url or DATABASE_URL
    if not url:
        raise MissingDatabaseURL(NO_DATABASE_URL)
    conn = psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S)
    conn.execute(f"SET search_path TO {_SEARCH_PATH}")  # a SET, not a startup option: poolers may drop those
    _ensure_vector(conn)  # register_vector needs the type; a fresh database has no extension yet
    register_vector(conn)
    return conn


def init_db(conn: psycopg.Connection) -> None:
    """Create the schema, extension and missing tables; existing data is kept. No-ops, no locks, when all exist."""
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA_NAME}")
    _ensure_vector(conn)
    conn.execute(SCHEMA)


LOCK_TIMEOUT = "5s"  # fail fast rather than queue behind a live turn (and stall every turn queued behind migrate)


def migrate(conn: psycopg.Connection) -> None:
    """init_db, then the locking DDL: old-table columns, the transcript view, browser grants and RLS, the agent's
    functions with role tutor_agent, the one-time move to per-user projects and step 3's backfills. One transaction."""
    init_db(conn)
    with conn.transaction():
        conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
        conn.execute(MIGRATION)
        conn.execute(RLS)
        conn.execute(FUNCTIONS_SQL)  # with its REVOKE, in this transaction
        conn.execute(DATA_MIGRATION)  # after the functions: it calls copy_template
        conn.execute(STARTER_DATA)
        conn.execute(STORAGE)  # after RLS: its policies read tutor.sources


def reset_schema(conn: psycopg.Connection) -> None:
    conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE")
    migrate(conn)


# --- projects and sources ---


def create_project(conn: psycopg.Connection, name: str, user_id: uuid.UUID) -> uuid.UUID:
    """A new empty project of the user's; names may repeat."""
    return conn.execute("INSERT INTO projects (user_id, name) VALUES (%s, %s) RETURNING id", (user_id, name)).fetchone()[0]


def template_id(conn: psycopg.Connection, slug: str, create: bool = False) -> uuid.UUID:
    """The starter template with this slug; `create` makes it (named after the slug) when missing."""
    row = conn.execute("SELECT id FROM projects WHERE template_slug = %s AND user_id IS NULL", (slug,)).fetchone()
    if row:
        return row[0]
    if not create:
        raise ValueError(f"no template {slug!r}")
    return conn.execute("INSERT INTO projects (user_id, name, template_slug) VALUES (NULL, %s, %s) RETURNING id",
                        (slug.replace("-", " ").capitalize(), slug)).fetchone()[0]


def list_projects(conn: psycopg.Connection) -> list[tuple[str, str, int]]:
    """(owner, name, source count) for every project: templates first (owner "template SLUG"), then by owner email."""
    return conn.execute(
        "SELECT coalesce(u.email, 'template ' || p.template_slug), p.name, count(s.id)::int FROM projects p "
        "LEFT JOIN auth.users u ON u.id = p.user_id LEFT JOIN sources s ON s.project_id = p.id "
        "GROUP BY p.id, u.email ORDER BY u.email NULLS FIRST, p.template_slug, p.name, p.created_at").fetchall()


def project_id(conn: psycopg.Connection, name: str | None, user_id: uuid.UUID) -> uuid.UUID:
    """The user's project with this name; None means their only project. Errors list their projects."""
    rows = conn.execute("SELECT id, name FROM projects WHERE user_id = %s ORDER BY name, created_at",
                        (user_id,)).fetchall()
    names = ", ".join(n for _, n in rows) or "none yet"
    if name is None:
        if len(rows) == 1:
            return rows[0][0]
        raise ValueError(f"pick a project with --project; projects: {names}")
    matches = [id_ for id_, n in rows if n == name]
    if len(matches) == 1:
        return matches[0]
    raise ValueError(f"{'several projects' if matches else 'no project'} named {name!r}; projects: {names}")


def upsert_source(conn: psycopg.Connection, project_id: uuid.UUID, name: str, kind: Literal["pdf", "web"],
                  origin: str) -> uuid.UUID:
    """Create the source, or refresh origin and ingested_at of an existing one, keeping its id.
    ponytail: ready from the start (searchable); a new one has no chunks until its ingest commits. The app's own
    uploads (step 5) go through pending and indexing instead."""
    return conn.execute(
        "INSERT INTO sources (project_id, name, kind, origin, status) VALUES (%s, %s, %s, %s, 'ready') "
        "ON CONFLICT (project_id, lower(name)) DO UPDATE SET origin = EXCLUDED.origin, ingested_at = now() RETURNING id",
        (project_id, name, kind, origin),
    ).fetchone()[0]


def remove_source(conn: psycopg.Connection, project_id: uuid.UUID, name: str) -> None:
    """Delete the source with its chunks and attempts (cascade)."""
    if conn.execute("DELETE FROM sources WHERE project_id = %s AND lower(name) = lower(%s)", (project_id, name)).rowcount == 0:
        raise ValueError(f"no source named {name!r} in this project")


# --- the agent's queries: Postgres functions (functions.sql), called through store.Store ---

FUNCTIONS_SQL = (Path(__file__).parent / "functions.sql").read_text()


def search(conn: psycopg.Connection, project_id: uuid.UUID, query: str, query_vec: list[float], k: int = 6, n: int = 30,
           source_ids: Sequence[uuid.UUID] | None = None, section_prefix: str | None = None) -> list[Hit]:
    return local(conn).search(project_id, query, query_vec, k, n, source_ids, section_prefix)


def claim_chat(conn: psycopg.Connection, chat_id: uuid.UUID, user_id: uuid.UUID) -> Claim | Busy | None:
    return local(conn).claim_chat(chat_id, user_id)


def release_chat(conn: psycopg.Connection, claim: Claim) -> None:
    local(conn).release_chat(claim)


def append_history(conn: psycopg.Connection, chat_id: uuid.UUID, user_id: uuid.UUID, expected_len: int,
                   new_messages: list[ModelMessage]) -> bool:
    return local(conn).append_history(chat_id, user_id, expected_len, new_messages)


def record_attempt(conn: psycopg.Connection, user_id: uuid.UUID, chat_id: uuid.UUID | None, source_id: uuid.UUID,
                   section_key: str, section_path: str, question: str, user_answer: str, score: int,
                   feedback: str) -> None:
    local(conn).record_attempt(user_id, chat_id, source_id, section_key, section_path, question, user_answer, score,
                               feedback)


def mastery(conn: psycopg.Connection, project_id: uuid.UUID, user_id: uuid.UUID) -> dict[Section, float | None]:
    """Every current section of the project (from chunks) -> mean of the user's last 3 scores, or None if never
    asked."""
    return local(conn).mastery(project_id, user_id)


def save_history(conn: psycopg.Connection, chat_id: uuid.UUID, messages: list[ModelMessage]) -> None:
    """Overwrite a chat's history (tests and setup; turns append with append_history)."""
    conn.execute("UPDATE chats SET history = %s::jsonb, updated_at = now() WHERE id = %s",
                 (ModelMessagesTypeAdapter.dump_json(messages).decode(), chat_id))


def user_id_for(conn: psycopg.Connection, email: str) -> uuid.UUID:
    """The Supabase Auth user with this email (case-insensitive)."""
    row = conn.execute("SELECT id FROM auth.users WHERE lower(email) = lower(%s)", (email,)).fetchone()
    if row is None:
        raise ValueError(f"no user {email}")
    return row[0]


def waiting(conn: psycopg.Connection) -> list[tuple]:
    """(email, joined, invited) of everyone on the waitlist, longest wait first; invited: they have an account but
    haven't opened the app yet."""
    return conn.execute("SELECT w.email, w.created_at, EXISTS (SELECT FROM auth.users u WHERE lower(u.email) = w.email) "
                        "FROM waitlist w ORDER BY w.created_at, w.email").fetchall()


# --- quiz picks ---

MASTERED = 2.0


def _weight(m: float | None) -> float:
    if m is None or m < 1.5:
        return 3
    return 2 if m < MASTERED else 0.5


def _label(s: Section) -> str:
    return f"{s.source} › {s.section_path}".lower()


def pick_section(conn: psycopg.Connection, project_id: uuid.UUID, user_id: uuid.UUID, scope: str | None,
                 rng: random.Random, chapter: str | None = None) -> Section | None:
    return choose_section(mastery(conn, project_id, user_id), scope, rng, chapter)


def choose_section(scores: dict[Section, float | None], scope: str | None, rng: random.Random,
                   chapter: str | None = None) -> Section | None:
    """Weighted pick favouring weak or unseen sections; scope matches "source › section path" by prefix, else
    substring, case-insensitive. `chapter` instead keeps the sections whose path is that chapter or lies under it."""
    candidates = sorted(scores, key=lambda s: (s.source, s.section_path, s.section_key))
    if chapter:
        ch = chapter.lower()
        candidates = [c for c in candidates
                      if c.section_path.lower() == ch or c.section_path.lower().startswith(f"{ch} ›")]
    elif scope:
        s = scope.lower()
        candidates = ([c for c in candidates if _label(c).startswith(s)]
                      or [c for c in candidates if s in _label(c)])
    if not candidates:
        return None
    return rng.choices(candidates, [_weight(scores[c]) for c in candidates])[0]
