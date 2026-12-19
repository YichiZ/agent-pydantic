-- Every query the agent runs during a chat, as Postgres functions. The CLI calls them over psycopg; the deployed
-- server calls them through Supabase's REST API (PostgREST RPC) as role tutor_agent, because its Daytona sandbox
-- reaches only port 443. Run by `tutor migrate` in one transaction, so a function never exists without the REVOKE.
--
-- SECURITY DEFINER: they run as their owner (the migrating role), so tutor_agent has no table grants at all. Each
-- chat or attempt function takes the user's id and filters on it.
-- ponytail: CREATE OR REPLACE can't change a signature or return type; drop the function first when one changes.

CREATE OR REPLACE FUNCTION tutor.catalog(p_project_id uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  -- sources: [[name, id]] by name; chapters: [[source_id, chapter]] by chapter
  SELECT jsonb_build_object(
    'sources', (SELECT coalesce(jsonb_agg(jsonb_build_array(name, id) ORDER BY name), '[]')
                FROM sources WHERE project_id = p_project_id),
    'chapters', (SELECT coalesce(jsonb_agg(jsonb_build_array(source_id, chapter) ORDER BY chapter), '[]')
                 FROM (SELECT DISTINCT c.source_id, c.chapter FROM chunks c JOIN sources s ON s.id = c.source_id
                       WHERE s.project_id = p_project_id) x))
$$;

-- Hybrid search: a vector and a full-text ranking of the project's chunks (optionally one source, optionally under a
-- section path prefix, matched literally), fused by reciprocal rank (k = 60, ties keep first appearance: vector leg
-- first), top p_k in fused order.
CREATE OR REPLACE FUNCTION tutor.search(p_project_id uuid, p_query text, p_vec text, p_k int DEFAULT 6,
                                        p_n int DEFAULT 30, p_source_id uuid DEFAULT NULL,
                                        p_section_prefix text DEFAULT NULL)
RETURNS TABLE (node_path text, section_path text, page_start int, page_end int, text text, source text, url text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  WITH pool AS (
    SELECT c.id, c.embedding, c.tsv FROM chunks c
    WHERE c.source_id IN (SELECT id FROM sources WHERE project_id = p_project_id)
      AND (p_source_id IS NULL OR c.source_id = p_source_id)
      AND (p_section_prefix IS NULL OR c.section_path LIKE
           replace(replace(replace(p_section_prefix, '\', '\\'), '%', '\%'), '_', '\_') || '%')
  ), legs AS (
    SELECT u.id, u.rnk, 0 AS leg
    FROM unnest(ARRAY(SELECT id FROM pool ORDER BY embedding <=> p_vec::vector LIMIT p_n))
         WITH ORDINALITY AS u(id, rnk)
    UNION ALL
    SELECT u.id, u.rnk, 1
    FROM unnest(ARRAY(SELECT id FROM pool, websearch_to_tsquery('english', p_query) q WHERE tsv @@ q
                      ORDER BY ts_rank(tsv, q) DESC LIMIT p_n))
         WITH ORDINALITY AS u(id, rnk)
  ), fused AS (
    SELECT id, sum(1::float8 / (60 + rnk)) AS score, min(leg * 1000000 + rnk) AS first_seen
    FROM legs GROUP BY id ORDER BY score DESC, first_seen LIMIT p_k
  )
  SELECT c.node_path, c.section_path, c.page_start, c.page_end, c.text, s.name, c.url
  FROM fused f JOIN chunks c ON c.id = f.id JOIN sources s ON s.id = c.source_id
  ORDER BY f.score DESC, f.first_seen
$$;

-- Every current section of the project (from chunks) with the mean of the user's last p_last_n scores, or NULL if
-- never asked. Attempts key on (source_id, section_key); the path comes from current chunks, so a renamed lesson
-- shows its new title with its old attempts.
CREATE OR REPLACE FUNCTION tutor.mastery(p_project_id uuid, p_user_id uuid, p_last_n int DEFAULT 3)
RETURNS TABLE (source_id uuid, source text, section_key text, section_path text, mastery float8)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  WITH ranked AS (
    SELECT a.source_id, a.section_key, a.score,
           row_number() OVER (PARTITION BY a.source_id, a.section_key ORDER BY a.asked_at DESC) AS rn
    FROM attempts a WHERE a.user_id = p_user_id
  )
  SELECT c.source_id, c.source, c.section_key, c.section_path, avg(r.score)::float8
  FROM (SELECT DISTINCT ch.source_id, s.name AS source, ch.section_key, ch.section_path
        FROM chunks ch JOIN sources s ON s.id = ch.source_id WHERE s.project_id = p_project_id) c
  LEFT JOIN ranked r ON r.source_id = c.source_id AND r.section_key = c.section_key AND r.rn <= p_last_n
  GROUP BY c.source_id, c.source, c.section_key, c.section_path
$$;

-- A section's chunks in reading order, and the user's last p_recent questions on it, newest first.
CREATE OR REPLACE FUNCTION tutor.quiz_material(p_source_id uuid, p_section_key text, p_user_id uuid, p_recent int)
RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  SELECT jsonb_build_object(
    'chunks', (SELECT coalesce(jsonb_agg(jsonb_build_array(node_path, section_path, page_start, page_end, text, url)
                                         ORDER BY ord), '[]')
               FROM chunks WHERE source_id = p_source_id AND section_key = p_section_key),
    'recent', (SELECT coalesce(jsonb_agg(question ORDER BY asked_at DESC), '[]')
               FROM (SELECT question, asked_at FROM attempts
                     WHERE user_id = p_user_id AND source_id = p_source_id AND section_key = p_section_key
                     ORDER BY asked_at DESC LIMIT p_recent) r))
$$;

-- (source_id, section_key) of the section with this path in the named source (name case-insensitive).
-- ponytail: two pages with the same title in one source share a section path; LIMIT 1 picks one of them.
CREATE OR REPLACE FUNCTION tutor.section_ref(p_project_id uuid, p_source text, p_section_path text)
RETURNS TABLE (source_id uuid, section_key text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  SELECT c.source_id, c.section_key FROM chunks c JOIN sources s ON s.id = c.source_id
  WHERE s.project_id = p_project_id AND lower(s.name) = lower(p_source) AND c.section_path = p_section_path
  ORDER BY c.ord LIMIT 1
$$;

CREATE OR REPLACE FUNCTION tutor.record_attempt(p_user_id uuid, p_chat_id uuid, p_source_id uuid, p_section_key text,
                                                p_section_path text, p_question text, p_user_answer text,
                                                p_score int, p_feedback text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  INSERT INTO attempts (user_id, chat_id, source_id, section_key, section_path, question, user_answer, score, feedback)
  VALUES (p_user_id, p_chat_id, p_source_id, p_section_key, p_section_path, p_question, p_user_answer, p_score,
          p_feedback)
$$;

-- The user's chat; no row if missing or someone else's. No lock: save with append_history.
CREATE OR REPLACE FUNCTION tutor.load_chat(p_chat_id uuid, p_user_id uuid)
RETURNS TABLE (id uuid, user_id uuid, project_id uuid, title text, history jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  SELECT c.id, c.user_id, c.project_id, c.title, c.history FROM chats c WHERE c.id = p_chat_id AND c.user_id = p_user_id
$$;

-- Optimistic save: append only if the history still has p_expected_len messages (as loaded). False if another turn
-- saved first, or the chat is gone or someone else's.
CREATE OR REPLACE FUNCTION tutor.append_history(p_chat_id uuid, p_user_id uuid, p_expected_len int,
                                                p_messages jsonb) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  WITH saved AS (
    UPDATE chats SET history = history || p_messages, updated_at = now()
    WHERE id = p_chat_id AND user_id = p_user_id AND jsonb_array_length(history) = p_expected_len
    RETURNING 1
  )
  SELECT count(*) = 1 FROM saved
$$;

-- Adds p_delta to today's (UTC) site-wide turn count and returns it: +1 counts a turn, -1 takes it back.
-- ponytail: a turn that spans midnight UTC takes its count back from the new day; pass the day if that matters.
CREATE OR REPLACE FUNCTION tutor.bump_turns(p_delta int) RETURNS int
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public AS $$
  INSERT INTO usage (day, turns) VALUES ((now() AT TIME ZONE 'utc')::date, greatest(p_delta, 0))
  ON CONFLICT (day) DO UPDATE SET turns = usage.turns + p_delta
  RETURNING turns
$$;

-- Least privilege: Postgres grants EXECUTE to PUBLIC by default, and the browser's roles (anon, authenticated) can
-- reach schema tutor; a SECURITY DEFINER function they could call would read anyone's chats. Only tutor_agent (the
-- server's JWT role, switched to by PostgREST's `authenticator`) may execute them.
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tutor_agent') THEN CREATE ROLE tutor_agent NOLOGIN; END IF;
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticator') THEN GRANT tutor_agent TO authenticator; END IF;
END $$;
GRANT USAGE ON SCHEMA tutor TO tutor_agent;
REVOKE EXECUTE ON FUNCTION tutor.catalog, tutor.search, tutor.mastery, tutor.quiz_material, tutor.section_ref,
  tutor.record_attempt, tutor.load_chat, tutor.append_history, tutor.bump_turns FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION tutor.catalog, tutor.search, tutor.mastery, tutor.quiz_material, tutor.section_ref,
  tutor.record_attempt, tutor.load_chat, tutor.append_history, tutor.bump_turns TO tutor_agent;
