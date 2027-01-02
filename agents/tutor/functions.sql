-- Every query the agent runs during a chat, as Postgres functions. Plain queries only: any logic on the results
-- (search fusion, mastery averages) is Python's, in store.py. The CLI calls them over psycopg; the deployed server
-- calls them through Supabase's REST API (PostgREST RPC) as role tutor_agent, because its Daytona sandbox reaches
-- only port 443. Run by `tutor migrate` in one transaction, so a function never exists without the REVOKE.
--
-- SECURITY DEFINER: they run as their owner (the migrating role), so tutor_agent has no table grants at all. Each
-- chat or attempt function takes the user's id (`uid`) and filters on it. The browser's functions (bottom) take the
-- user from the JWT (auth.uid()), never an argument.
-- Searchable sources: status 'ready' and not hidden, and only their current version of chunks (§4.3). A link that
-- has been indexed before (meta.indexed_at) stays searchable at its current version while a Refresh runs or after
-- one fails: the new version only replaces it at commit (§5.5).
-- search_path ends in pg_temp so a session's temp tables can't shadow ours (Postgres docs, SECURITY DEFINER).
-- Parameter names are the REST API's argument names. In a SQL function a column wins over a parameter of the same
-- name, so parameters are named unlike any column, or written function.parameter where they share one.

-- Every run drops every function in the schema and recreates the ones below, so a changed signature or return type
-- just works and a retired one goes away. No list to keep in step: parallel branches each add functions without
-- touching shared lines. Trigger functions are left alone (nothing here makes one). All in migrate's transaction:
-- callers see the old set until it commits.
DO $$ DECLARE f regprocedure; BEGIN
  FOR f IN SELECT oid::regprocedure FROM pg_proc
           WHERE pronamespace = 'tutor'::regnamespace AND prokind = 'f' AND prorettype <> 'trigger'::regtype LOOP
    EXECUTE format('DROP FUNCTION %s', f);
  END LOOP;
END $$;

-- {"sources": [[name, id, collection or null]] by name, "chapters": [[source_id, chapter]] by chapter} of the
-- project's searchable sources. A collection ("Hello Interview") groups sources, by meta.
CREATE FUNCTION tutor.catalog(project uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT jsonb_build_object(
    'sources', (SELECT coalesce(jsonb_agg(jsonb_build_array(s.name, s.id, s.meta->>'collection') ORDER BY s.name),
                                '[]')
                FROM sources s WHERE s.project_id = project AND (s.status = 'ready' OR s.meta ? 'indexed_at')
                  AND s.hidden_at IS NULL),
    'chapters', (SELECT coalesce(jsonb_agg(jsonb_build_array(x.source_id, x.chapter) ORDER BY x.chapter), '[]')
                 FROM (SELECT DISTINCT c.source_id, c.chapter
                       FROM chunks c JOIN sources s ON s.id = c.source_id AND c.version = s.version
                       WHERE s.project_id = project AND (s.status = 'ready' OR s.meta ? 'indexed_at')
                         AND s.hidden_at IS NULL) x))
$$;

-- The project's searchable chunks (optionally of some sources, optionally under a section path prefix) ranked two
-- ways, as rows:
-- leg 1 by vector distance, leg 2 by full-text rank of the query, each 1..n (ties by id). At most 2n rows.
-- Each leg sorts only (id, distance or rank) and keeps n (a top-n sort); the wide columns are joined after. `vec` is
-- typed vector so it is parsed once, not per row.
CREATE FUNCTION tutor.search_candidates(project uuid, query text, vec vector, n int DEFAULT 30,
                                        srcs uuid[] DEFAULT NULL, prefix text DEFAULT NULL)
RETURNS TABLE (leg int, rnk int, id uuid, node_path text, section_path text, page_start int, page_end int,
               text text, source text, url text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH pool AS (
    SELECT c.id, c.embedding, c.tsv FROM chunks c JOIN sources s ON s.id = c.source_id AND c.version = s.version
    WHERE s.project_id = project AND (s.status = 'ready' OR s.meta ? 'indexed_at') AND s.hidden_at IS NULL
      AND (srcs IS NULL OR c.source_id = ANY (srcs))
      AND (prefix IS NULL OR starts_with(c.section_path, prefix))
  ), by_vector AS (
    SELECT p.id, p.embedding <=> vec AS dist FROM pool p ORDER BY dist, p.id LIMIT n
  ), by_text AS (
    SELECT p.id, ts_rank(p.tsv, q) AS r FROM pool p, websearch_to_tsquery('english', query) q
    WHERE p.tsv @@ q ORDER BY r DESC, p.id LIMIT n
  ), legs AS (
    SELECT 1 AS leg, row_number() OVER (ORDER BY v.dist, v.id) AS rnk, v.id FROM by_vector v
    UNION ALL
    SELECT 2, row_number() OVER (ORDER BY t.r DESC, t.id), t.id FROM by_text t
  )
  SELECT l.leg, l.rnk::int, c.id, c.node_path, c.section_path, c.page_start, c.page_end, c.text, s.name, c.url
  FROM legs l JOIN chunks c ON c.id = l.id JOIN sources s ON s.id = c.source_id
$$;

-- [[source_id, source, section_key, section_path, [the user's last last_n scores, newest first]]] for every current
-- section of the project (from chunks). Attempts key on (source_id, section_key), so a renamed lesson shows its new
-- title with its old attempts. One jsonb value, not rows: hosted PostgREST cuts a set of rows at 1000.
-- Only a project of uid's ([] otherwise): defence in depth behind claim_chat (§4.3).
CREATE FUNCTION tutor.mastery(project uuid, uid uuid, last_n int DEFAULT 3) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_array(x.source_id, x.source, x.section_key, x.section_path,
    (SELECT coalesce(jsonb_agg(r.score ORDER BY r.asked_at DESC), '[]')
     FROM (SELECT a.score, a.asked_at FROM attempts a
           WHERE a.user_id = uid AND a.source_id = x.source_id AND a.section_key = x.section_key
           ORDER BY a.asked_at DESC LIMIT last_n) r))), '[]')
  FROM (SELECT DISTINCT c.source_id, s.name AS source, c.section_key, c.section_path
        FROM chunks c JOIN sources s ON s.id = c.source_id AND c.version = s.version
                      JOIN projects p ON p.id = s.project_id AND p.user_id = uid
        WHERE s.project_id = project AND (s.status = 'ready' OR s.meta ? 'indexed_at') AND s.hidden_at IS NULL) x
$$;

-- {"chunks": [[node_path, section_path, page_start, page_end, text, url]] in reading order, "recent": the user's last
-- `recent` questions on the section, newest first}. No chunks unless the source is in a project of uid's (§4.3).
CREATE FUNCTION tutor.quiz_material(src uuid, section text, uid uuid, recent int) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT jsonb_build_object(
    'chunks', (SELECT coalesce(jsonb_agg(jsonb_build_array(c.node_path, c.section_path, c.page_start, c.page_end,
                                                           c.text, c.url) ORDER BY c.ord), '[]')
               FROM chunks c JOIN sources s ON s.id = c.source_id AND c.version = s.version
                             JOIN projects p ON p.id = s.project_id AND p.user_id = uid
               WHERE c.source_id = src AND c.section_key = section AND (s.status = 'ready' OR s.meta ? 'indexed_at')
                 AND s.hidden_at IS NULL),
    'recent', (SELECT coalesce(jsonb_agg(r.question ORDER BY r.asked_at DESC), '[]')
               FROM (SELECT a.question, a.asked_at FROM attempts a
                     WHERE a.user_id = uid AND a.source_id = src AND a.section_key = section
                     ORDER BY a.asked_at DESC LIMIT recent) r))
$$;

-- (source_id, section_key) of the section with this path in the named source (name case-insensitive), or no row.
-- ponytail: two pages with the same title in one source share a section path; LIMIT 1 picks one of them.
CREATE FUNCTION tutor.section_ref(project uuid, source_name text, path text)
RETURNS TABLE (source_id uuid, section_key text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT c.source_id, c.section_key FROM chunks c JOIN sources s ON s.id = c.source_id AND c.version = s.version
  WHERE s.project_id = project AND (s.status = 'ready' OR s.meta ? 'indexed_at') AND s.hidden_at IS NULL
    AND lower(s.name) = lower(source_name) AND c.section_path = path
  ORDER BY c.ord LIMIT 1
$$;

-- Nothing: saves one graded quiz answer.
CREATE FUNCTION tutor.record_attempt(uid uuid, chat uuid, src uuid, section text, path text, question text,
                                     answer text, score int, feedback text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  INSERT INTO attempts (user_id, chat_id, source_id, section_key, section_path, question, user_answer, score, feedback)
  VALUES (uid, chat, src, section, path, record_attempt.question, answer, record_attempt.score,
          record_attempt.feedback)
$$;

-- Claims the user's chat for one turn and returns it: {"claimed": true, "busy_until", "id", ..., "turn_state"};
-- {"claimed": false}
-- if another turn holds it (refused before any model call); NULL if missing or someone else's. The claim lasts
-- 150 s, longer than a turn may run, so a crashed server's claim lapses by itself. A chat counts as the user's only
-- in a project of theirs, so catalog, search_candidates and section_ref (which take the claimed chat's project) only
-- ever search the user's own project (§4.3; RLS on chats_insert is the first guard).
CREATE FUNCTION tutor.claim_chat(chat uuid, uid uuid) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH claimed AS (
    UPDATE chats c SET busy_until = now() + interval '150 seconds'
    WHERE c.id = chat AND c.user_id = uid AND (c.busy_until IS NULL OR c.busy_until < now())
      AND EXISTS (SELECT FROM projects p WHERE p.id = c.project_id AND p.user_id = uid)
    RETURNING c.id, c.user_id, c.project_id, c.title, c.history, c.busy_until, c.turn_state, c.kind
  )
  SELECT CASE
    WHEN EXISTS (SELECT FROM claimed) THEN
      (SELECT jsonb_build_object('claimed', true, 'busy_until', k.busy_until, 'id', k.id, 'user_id', k.user_id,
                                 'project_id', k.project_id, 'title', k.title, 'history', k.history,
                                 'turn_state', k.turn_state, 'kind', k.kind) FROM claimed k)
    WHEN EXISTS (SELECT FROM chats c JOIN projects p ON p.id = c.project_id AND p.user_id = uid
                 WHERE c.id = chat AND c.user_id = uid) THEN '{"claimed": false}'::jsonb
  END
$$;

-- Nothing: lets go of a claim after a turn that didn't save; only that claim, so a lapsed turn can't free a newer one.
CREATE FUNCTION tutor.release_chat(chat uuid, uid uuid, claimed_until timestamptz) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  UPDATE chats c SET busy_until = NULL WHERE c.id = chat AND c.user_id = uid AND c.busy_until = claimed_until
$$;

-- Whether it saved the turn (and let go of the chat) with the chat's new turn_state. Second guard behind claim_chat:
-- appends only if the history still has expected_len messages (as claimed), so a turn whose claim lapsed can't save
-- over a newer one.
CREATE FUNCTION tutor.append_history(chat uuid, uid uuid, expected_len int, messages jsonb, state jsonb) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH saved AS (
    UPDATE chats c SET history = c.history || messages, turn_state = state, updated_at = now(), busy_until = NULL
    WHERE c.id = chat AND c.user_id = uid AND jsonb_array_length(c.history) = expected_len
    RETURNING 1
  )
  SELECT count(*) = 1 FROM saved
$$;

-- {"id", "today"}: logs a pending turn and returns today's (UTC) site-wide count of turns that reached or are reaching
-- the model (pending, ok or failed; end_quiz and Learn's start_over never do), this one included. The server settles it with finish_turn.
-- `counts`: the turn uses the user's monthly message allowance (everything but the free buttons); at the limit it
-- returns use_allowance's {"error": "limit", ...} instead and nothing reaches the model.
-- ponytail: concurrent turns can each see the other as uncounted and overshoot the cap by a few; it is a backstop.
CREATE FUNCTION tutor.begin_turn(uid uuid, chat uuid, turn_meta jsonb, counts boolean DEFAULT false) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE new_id bigint; n int; taken jsonb;
BEGIN
  IF counts THEN
    taken := use_allowance(uid, 'turn', chat, turn_meta);
    IF taken ? 'error' THEN RETURN taken; END IF;
    new_id := (taken->>'id')::bigint;
  ELSE
    INSERT INTO activity_log (user_id, kind, outcome, chat_id, meta) VALUES (uid, 'turn', 'pending', chat, turn_meta)
    RETURNING id INTO new_id;
  END IF;
  SELECT count(*) INTO n FROM activity_log a
  WHERE a.kind = 'turn' AND a.outcome IN ('pending', 'ok', 'failed')
    AND coalesce(a.meta->>'button', '') NOT IN ('end_quiz', 'start_over')
    AND a.created_at >= date_trunc('day', now(), 'UTC');
  RETURN jsonb_build_object('id', new_id, 'today', n);
END $$;

-- Nothing: settles a pending turn as ok, failed or limit (refused before the model: not counted), merging turn_meta.
-- Only a pending one, so a leaked token can't relabel today's counted turns and switch the cap off.
CREATE FUNCTION tutor.finish_turn(turn bigint, result text, turn_meta jsonb) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  UPDATE activity_log a SET outcome = result, meta = a.meta || turn_meta WHERE a.id = turn AND a.outcome = 'pending'
$$;

-- --- Monthly allowances (§4.5.1) ---

-- The user's plan: 'premium' only when auth app_metadata's plan is exactly 'premium' (only the service key writes
-- it), else 'free', so a missing or mistyped value never means unlimited. Internal.
CREATE FUNCTION tutor.user_plan(uid uuid) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT CASE WHEN (SELECT u.raw_app_meta_data->>'plan' FROM auth.users u WHERE u.id = uid) = 'premium'
              THEN 'premium' ELSE 'free' END
$$;

-- The plan's value for one of the four user limits: messages and projects a month, kb_bytes and file_bytes in total.
-- NULL, unlimited, for premium; the space checks rely on that: IF x > NULL is not taken. Also NULL for an unknown name.
-- Internal.
CREATE FUNCTION tutor.limit_value(plan text, what text) RETURNS bigint
LANGUAGE sql IMMUTABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT CASE WHEN plan = 'free' THEN
    CASE what WHEN 'messages' THEN 100 WHEN 'projects' THEN 2
              WHEN 'kb_bytes' THEN 25 * 1024 * 1024 WHEN 'file_bytes' THEN 25 * 1024 * 1024 END
  END::bigint
$$;

-- {"limit", "used", "max", "resets_on"} of the user's monthly allowance for activity kind 'turn' (limit "messages")
-- or 'project' ("projects"): this month's (UTC) counted rows that are pending or ok; max is the user's plan's,
-- null for unlimited. Internal.
CREATE FUNCTION tutor.allowance(uid uuid, what text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT jsonb_build_object('limit', l.name,
    'used', (SELECT count(*) FROM activity_log a
             WHERE a.user_id = uid AND a.kind = what AND a.counted AND a.outcome IN ('pending', 'ok')
               AND a.created_at >= date_trunc('month', now(), 'UTC')),
    'max', limit_value(user_plan(uid), l.name),
    'resets_on', to_char(date_trunc('month', now() AT TIME ZONE 'UTC') + interval '1 month', 'YYYY-MM-DD'))
  FROM (SELECT CASE what WHEN 'turn' THEN 'messages' WHEN 'project' THEN 'projects' END AS name) l
$$;

-- {"id"} of a new counted, pending row of this kind ('turn' or 'project') when the user has allowance left, else
-- {"error": "limit", "limit", "used", "max", "resets_on"} (the 429 body) and a row with outcome 'limit', not counted.
-- Under the per-user lock, so parallel requests can't both take the last unit. Settled with finish_turn. Internal.
CREATE FUNCTION tutor.use_allowance(uid uuid, what text, chat uuid, turn_meta jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE left_ jsonb; new_id bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  left_ := allowance(uid, what);
  IF (left_->>'max') IS NOT NULL AND (left_->>'used')::bigint >= (left_->>'max')::bigint THEN  -- null max: unlimited
    INSERT INTO activity_log (user_id, kind, outcome, chat_id, meta) VALUES (uid, what, 'limit', chat, turn_meta);
    RETURN jsonb_build_object('error', 'limit') || left_;
  END IF;
  INSERT INTO activity_log (user_id, kind, counted, outcome, chat_id, meta)
  VALUES (uid, what, true, 'pending', chat, turn_meta) RETURNING id INTO new_id;
  RETURN jsonb_build_object('id', new_id);
END $$;

-- --- Starter projects (§4.6) ---

-- The new project's id: the user's own copy of a template, with its searchable sources and their passages, copied in
-- SQL (no re-embedding). Copies point back with template_id and template_source_id; starter content takes no space
-- (db_bytes 0, no file). Internal: called by ensure_starter_projects and migrate's data migration.
CREATE FUNCTION tutor.copy_template(uid uuid, slug text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE tmpl uuid; copied uuid;
BEGIN
  SELECT p.id INTO tmpl FROM projects p WHERE p.template_slug = slug AND p.user_id IS NULL;
  IF tmpl IS NULL THEN RAISE EXCEPTION 'no template %', slug; END IF;
  INSERT INTO projects (user_id, name, template_id, starter_prompts)
  SELECT uid, p.name, p.id, p.starter_prompts FROM projects p WHERE p.id = tmpl RETURNING id INTO copied;
  WITH copies AS (
    INSERT INTO sources (project_id, name, kind, origin, template_source_id, status, meta)
    SELECT copied, s.name, s.kind, s.origin, s.id, 'ready',
           s.meta || jsonb_build_object('passages', (SELECT count(*) FROM chunks c
                                                     WHERE c.source_id = s.id AND c.version = s.version))
    FROM sources s
    WHERE s.project_id = tmpl AND s.status = 'ready' AND s.hidden_at IS NULL
    RETURNING id, template_source_id
  )
  INSERT INTO chunks (source_id, ord, section_key, url, node_path, section_path, chapter, page_start, page_end, text,
                      embedding)
  SELECT k.id, c.ord, c.section_key, c.url, c.node_path, c.section_path, c.chapter, c.page_start, c.page_end, c.text,
         c.embedding
  FROM copies k JOIN sources s ON s.id = k.template_source_id JOIN chunks c ON c.source_id = s.id
                                                                          AND c.version = s.version;
  RETURN copied;
END $$;

-- Nothing: logs a visit for the caller when their latest activity is over an hour old, or they have none (§4.7).
CREATE FUNCTION tutor.touch_activity() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  INSERT INTO activity_log (user_id, kind) SELECT auth.uid(), 'visit'
  WHERE NOT EXISTS (SELECT FROM activity_log a WHERE a.user_id = auth.uid() AND a.created_at > now() - interval '1 hour')
$$;

-- Whether the site is at 95% of Supabase Free's 500 MB database or 1 GB Storage: seeding and uploads pause
-- (§4.5.1). Storage is the bucket objects' sizes where Supabase Storage exists, and never less than the files the
-- sources declare (pending uploads included).
CREATE FUNCTION tutor.capacity_paused() RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE files bigint;
BEGIN
  IF pg_database_size(current_database()) >= 0.95 * 500 * 1024 * 1024 THEN RETURN true; END IF;
  SELECT coalesce(sum(s.byte_size), 0) INTO files FROM sources s;
  IF to_regclass('storage.objects') IS NOT NULL THEN
    EXECUTE 'SELECT greatest($1, coalesce(sum((o.metadata->>''size'')::bigint), 0)) FROM storage.objects o'
      INTO files USING files;
  END IF;
  RETURN files >= 0.95 * 1024 * 1024 * 1024;
END $$;

-- Nothing: the browser calls it on every app load. Records the visit; the first time (a 'seed' row marks it), copies
-- Agentic System Design for the caller (L6). Paused at capacity: seeded on a later load. The per-user lock makes
-- parallel loads seed once.
CREATE FUNCTION tutor.ensure_starter_projects() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid();
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  PERFORM touch_activity();
  DELETE FROM waitlist w USING auth.users u WHERE u.id = uid AND w.email = lower(u.email);  -- they're in
  IF capacity_paused() THEN RETURN; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  IF EXISTS (SELECT FROM activity_log a WHERE a.user_id = uid AND a.kind = 'seed') THEN RETURN; END IF;
  INSERT INTO activity_log (user_id, kind) VALUES (uid, 'seed');
  PERFORM copy_template(uid, 'agentic-system-design');
END $$;

-- The template slugs the user may Start from: Agentic System Design for everyone, AI Engineering for legacy users
-- (those migrated in step 2, marked by a 'legacy' row). Internal.
CREATE FUNCTION tutor.allowed_templates(uid uuid) RETURNS text[]
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT CASE WHEN EXISTS (SELECT FROM activity_log a WHERE a.user_id = uid AND a.kind = 'legacy')
    THEN '{agentic-system-design,ai-engineering}'::text[] ELSE '{agentic-system-design}'::text[] END
$$;

-- --- The browser's functions: the caller is auth.uid() ---

-- The id of the caller's copy of the template: the one they have, else a new copy (Start from …). Doesn't use the
-- monthly project allowance. Raises for a template they may not start from, and while capacity is paused.
CREATE FUNCTION tutor.start_from_template(slug text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid(); existing uuid;
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  IF NOT coalesce(slug = ANY (allowed_templates(uid)), false) THEN
    RAISE EXCEPTION 'you can''t start from %', slug USING ERRCODE = 'insufficient_privilege';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));  -- one copy, even from parallel clicks
  SELECT p.id INTO existing FROM projects p JOIN projects t ON t.id = p.template_id
  WHERE p.user_id = uid AND t.template_slug = slug ORDER BY p.created_at LIMIT 1;
  IF existing IS NOT NULL THEN RETURN existing; END IF;
  IF capacity_paused() THEN RAISE EXCEPTION 'Starter content is temporarily unavailable'; END IF;
  RETURN copy_template(uid, slug);
END $$;

-- Nothing: hides one of the caller's starter rows (Knowledge Base "Hide"); its passages and quiz history stay, and
-- restore_starter_sources brings it back. Anything else (a user's own source, someone else's row) raises.
CREATE FUNCTION tutor.hide_source(source uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
BEGIN
  UPDATE sources s SET hidden_at = coalesce(s.hidden_at, now()) FROM projects p
  WHERE s.id = source AND p.id = s.project_id AND p.user_id = auth.uid() AND s.template_source_id IS NOT NULL;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'not one of your starter sources' USING ERRCODE = 'insufficient_privilege';
  END IF;
END $$;

-- How many of the caller's hidden starter rows in the project it showed again (0 for someone else's project).
CREATE FUNCTION tutor.restore_starter_sources(project uuid) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid(); n int;
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  UPDATE sources s SET hidden_at = NULL FROM projects p
  WHERE s.project_id = project AND p.id = s.project_id AND p.user_id = uid
    AND s.template_source_id IS NOT NULL AND s.hidden_at IS NOT NULL;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- The caller's plan, allowances, space and Start from … choices (Profile, chat input, Knowledge Base header):
-- {"plan": "free"|"premium", "messages": {used, max, resets_on}, "projects": {…}, "kb_bytes": {used, max}, "file_bytes": {used, max},
--  "templates": [slug]}. Every max is null, unlimited, for premium. Space counts the caller's own sources, not
-- starter rows.
CREATE FUNCTION tutor.my_usage() RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid(); kb bigint; files bigint;
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  SELECT coalesce(sum(s.db_bytes), 0), coalesce(sum(s.byte_size), 0) INTO kb, files
  FROM sources s JOIN projects p ON p.id = s.project_id WHERE p.user_id = uid AND s.template_source_id IS NULL;
  RETURN jsonb_build_object('plan', user_plan(uid),
    'messages', allowance(uid, 'turn') - 'limit', 'projects', allowance(uid, 'project') - 'limit',
    'kb_bytes', jsonb_build_object('used', kb, 'max', limit_value(user_plan(uid), 'kb_bytes')),
    'file_bytes', jsonb_build_object('used', files, 'max', limit_value(user_plan(uid), 'file_bytes')),
    'templates', to_jsonb(allowed_templates(uid)));
END $$;

-- Nothing: asks for the caller's account to be deleted (Settings → Delete my account). The clean-up job
-- (tutor-cleanup) deletes it at its next run, with no warning; one request row per user, however often it's called.
CREATE FUNCTION tutor.delete_my_account() RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid();
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  INSERT INTO activity_log (user_id, kind) SELECT uid, 'delete_request'
  WHERE NOT EXISTS (SELECT FROM activity_log a WHERE a.user_id = uid AND a.kind = 'delete_request');
END $$;

-- --- The clean-up job (tutor-cleanup, as service_role; §4.7 and the plan's step 7 rules) ---

-- {"free_accounts", "ever_warned", "accounts": [{id, email, state, last_active, warned_at, failed_days, passages,
-- file_bytes}]} of every account (or only `only_user`, the re-check just before deleting) that has something due.
-- User state is auth app_metadata (plan, never_delete, warned_at, warn_failed_days); last activity is the latest
-- activity_log row, else sign-up. state:
--   delete_request   asked in Settings; deleted at the next run, no warning
--   delete_inactive  free, idle 45+ days, warned 7+ days ago and idle since
--   warn             free, idle 38+ days, no warning since the last activity
-- never_delete accounts are never listed, not even with a request; premium ones only with a request.
CREATE FUNCTION tutor.cleanup_accounts(only_user uuid DEFAULT NULL) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH u AS (
    SELECT u.id, u.email, coalesce(u.raw_app_meta_data->>'plan', 'free') AS plan,
           coalesce((u.raw_app_meta_data->>'never_delete')::boolean, false) AS never_delete,
           (u.raw_app_meta_data->>'warned_at')::timestamptz AS warned_at,
           coalesce(u.raw_app_meta_data->'warn_failed_days', '[]') AS failed_days,
           coalesce((SELECT max(a.created_at) FROM activity_log a WHERE a.user_id = u.id), u.created_at) AS last_active,
           EXISTS (SELECT FROM activity_log a WHERE a.user_id = u.id AND a.kind = 'delete_request') AS requested
    FROM auth.users u WHERE only_user IS NULL OR u.id = only_user
  ), s AS (
    SELECT u.*, CASE
      WHEN u.never_delete THEN 'exempt'
      WHEN u.requested THEN 'delete_request'
      WHEN u.plan <> 'free' THEN 'exempt'
      WHEN u.last_active <= now() - interval '45 days' AND u.warned_at > u.last_active
           AND u.warned_at <= now() - interval '7 days' THEN 'delete_inactive'
      WHEN u.last_active <= now() - interval '38 days' AND (u.warned_at IS NULL OR u.warned_at <= u.last_active)
           THEN 'warn'
      ELSE 'active' END AS state
    FROM u
  )
  SELECT jsonb_build_object(
    'free_accounts', count(*) FILTER (WHERE s.plan = 'free' AND NOT s.never_delete),
    'ever_warned', coalesce(bool_or(s.warned_at IS NOT NULL), false),
    'accounts', coalesce(jsonb_agg(jsonb_build_object(
      'id', s.id, 'email', s.email, 'state', s.state, 'last_active', s.last_active, 'warned_at', s.warned_at,
      'failed_days', s.failed_days,
      'passages', (SELECT coalesce(sum((x.meta->>'passages')::bigint), 0) FROM sources x JOIN projects p
                   ON p.id = x.project_id WHERE p.user_id = s.id),
      'file_bytes', (SELECT coalesce(sum(x.byte_size), 0) FROM sources x JOIN projects p ON p.id = x.project_id
                     WHERE p.user_id = s.id)) ORDER BY s.last_active, s.id)
      FILTER (WHERE s.state NOT IN ('active', 'exempt')), '[]'))
  FROM s
$$;

-- {"stuck": [{id, user_id}] of user sources pending for over 30 minutes since they last moved (added, re-ingested
-- or started), "orphans": [path] of kb-files objects over an hour old whose {uid}/{source_id}.ext matches no source
-- of that user ([] when Storage isn't there). Read-only: the job removes the files through the Storage API, then
-- calls fail_stuck_sources.
CREATE FUNCTION tutor.cleanup_files() RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE stuck jsonb; orphans jsonb := '[]';
BEGIN
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', s.id, 'user_id', p.user_id) ORDER BY s.id), '[]') INTO stuck
  FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE s.status = 'pending' AND p.user_id IS NOT NULL
    AND greatest(s.created_at, s.ingested_at, coalesce(s.job_started_at, '-infinity')) < now() - interval '30 minutes';
  IF to_regclass('storage.objects') IS NOT NULL THEN
    EXECUTE $q$
      SELECT coalesce(jsonb_agg(o.name ORDER BY o.name), '[]') FROM storage.objects o
      WHERE o.bucket_id = 'kb-files' AND o.created_at < now() - interval '1 hour'
        AND NOT EXISTS (SELECT FROM tutor.sources s JOIN tutor.projects p ON p.id = s.project_id
                        WHERE p.user_id::text = split_part(o.name, '/', 1)
                          AND s.id::text = split_part(split_part(o.name, '/', 2), '.', 1))$q$ INTO orphans;
  END IF;
  RETURN jsonb_build_object('stuck', stuck, 'orphans', orphans);
END $$;

-- How many of these sources it failed (meta.error 'stuck'): only those still pending for over 30 minutes. Like
-- step 5's expire_pending, they stop holding file storage (byte_size 0).
CREATE FUNCTION tutor.fail_stuck_sources(ids uuid[]) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE n int;
BEGIN
  UPDATE sources s SET status = 'failed', byte_size = 0, meta = s.meta || '{"error": "stuck"}'
  WHERE s.id = ANY (ids) AND s.status = 'pending'
    AND greatest(s.created_at, s.ingested_at, coalesce(s.job_started_at, '-infinity')) < now() - interval '30 minutes';
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- {"db_bytes", "db_max", "file_bytes", "file_max"}: how full Supabase Free is (500 MB database, 1 GB Storage, all
-- buckets). The job alerts the owner at 80% (§4.5.1); step 5's capacity_paused() pauses at 95%.
CREATE FUNCTION tutor.capacity_usage() RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE files bigint := 0;
BEGIN
  IF to_regclass('storage.objects') IS NOT NULL THEN
    EXECUTE 'SELECT coalesce(sum((metadata->>''size'')::bigint), 0) FROM storage.objects' INTO files;
  END IF;
  RETURN jsonb_build_object('db_bytes', pg_database_size(current_database()), 'db_max', 500 * 1024 * 1024,
                            'file_bytes', files, 'file_max', 1024 * 1024 * 1024);
END $$;

-- --- Uploads and indexing (step 5, §4.4, §4.5.1, §5) ---

-- Nothing: fails the user's sources pending for over 30 minutes (the tab closed mid-upload), so they stop holding file
-- storage and the pending cap. A file they left is deleted with the row by the browser, or by the clean-up job.
-- Internal: called by can_add_source and claim_source.
CREATE FUNCTION tutor.expire_pending(uid uuid) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  -- The same rule and reason as the clean-up job's fail_stuck_sources.
  UPDATE sources s SET status = 'failed', byte_size = 0, meta = s.meta || '{"error": "stuck"}'
  FROM projects p
  WHERE p.id = s.project_id AND p.user_id = uid AND s.status = 'pending' AND s.template_source_id IS NULL
    AND greatest(s.created_at, s.ingested_at, coalesce(s.job_started_at, '-infinity')) < now() - interval '30 minutes'
$$;

-- MB left of a byte limit, one decimal, for the messages: "2.0". Internal.
CREATE FUNCTION tutor.mb_left(used bigint, max_bytes bigint) RETURNS text
LANGUAGE sql IMMUTABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT round(greatest(max_bytes - used, 0) / 1048576.0, 1)::text
$$;

-- Nothing, or raises the reason the user can't add a source with this declared file size (the browser's insert
-- trigger calls it, §4.5.1 rule 3): uploads paused, the 25 MB file limit, 10 pending sources, file storage for the
-- size, or no knowledge base space left. Under the per-user lock, so parallel inserts can't overshoot; stuck pending
-- sources expire first. Internal.
CREATE FUNCTION tutor.can_add_source(uid uuid, size bigint) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE kb bigint; files bigint; pending int;
  kb_max bigint := limit_value(user_plan(uid), 'kb_bytes');
  files_max bigint := limit_value(user_plan(uid), 'file_bytes');
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  PERFORM expire_pending(uid);
  IF capacity_paused() THEN
    RAISE EXCEPTION 'Uploads are paused for everyone for now while we make room. Try again later.';
  END IF;
  IF size IS NULL OR size < 0 OR size > 25 * 1024 * 1024 THEN
    RAISE EXCEPTION 'This PDF is over 25 MB. Try splitting or compressing it.';
  END IF;
  SELECT coalesce(sum(s.db_bytes), 0), coalesce(sum(s.byte_size), 0), count(*) FILTER (WHERE s.status = 'pending')
  INTO kb, files, pending
  FROM sources s JOIN projects p ON p.id = s.project_id WHERE p.user_id = uid AND s.template_source_id IS NULL;
  IF pending >= 10 THEN
    RAISE EXCEPTION 'You have 10 files still uploading. Wait for them to finish, then add more.';
  END IF;
  IF files + size > files_max THEN
    RAISE EXCEPTION 'Not enough file storage left (% of 25 MB). Remove a source to make room.', mb_left(files, files_max);
  END IF;
  IF kb >= kb_max THEN
    RAISE EXCEPTION 'Not enough space left (% of 25 MB). Remove a source to make room.', mb_left(kb, kb_max);
  END IF;
END $$;

-- The new project's id ({"id"}), or the 429 body {"error": "limit", "limit": "projects", ...} when this month's
-- allowance is used up (§4.5.1). Name 1–80 characters, trimmed; names may repeat.
CREATE FUNCTION tutor.create_project(project_name text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid(); clean text := btrim(project_name); taken jsonb; pid uuid;
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  IF clean IS NULL OR clean = '' OR char_length(clean) > 80 THEN
    RAISE EXCEPTION 'A project name must be 1 to 80 characters.' USING ERRCODE = 'check_violation';
  END IF;
  taken := use_allowance(uid, 'project', NULL, '{}');
  IF taken ? 'error' THEN RETURN taken; END IF;
  INSERT INTO projects (user_id, name) VALUES (uid, clean) RETURNING id INTO pid;
  UPDATE activity_log a SET outcome = 'ok', meta = jsonb_build_object('project_id', pid)
  WHERE a.id = (taken->>'id')::bigint;
  RETURN jsonb_build_object('id', pid);
END $$;

-- The indexing job's functions (claim_source to record_snapshot) set their own statement_timeout. PostgREST applies it
-- to the call in place of its login role's 8 s, which a stalled database can exceed. Keep it under store.py's
-- INDEX_TIMEOUT_S, so Postgres gives up before the client does.

-- The indexing job's claim on one of the user's own sources (§5.4): {"claimed": true, "lease", "project_id", "name",
-- "kind"} when it is pending, failed (Retry), a ready link (Refresh, step 6) or stale (indexing for over 5 minutes);
-- {"claimed": false} when another job holds it or it is a ready PDF; {"claimed": false, "error": "no_storage"} (and the source failed) when its real file
-- size, which replaces the declared one, no longer fits; NULL if missing or someone else's. An abandoned job's partial
-- passages go. `lease` must be presented by every later call, so a job that was taken over can't write.
CREATE FUNCTION tutor.claim_source(source uuid, uid uuid, real_size bigint DEFAULT NULL) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp
SET statement_timeout = '50s' AS $$
DECLARE src record; files bigint; lease timestamptz := clock_timestamp();
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  PERFORM expire_pending(uid);
  SELECT s.* INTO src FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE s.id = source AND p.user_id = uid AND s.template_source_id IS NULL FOR UPDATE OF s;
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF NOT (src.status IN ('pending', 'failed') OR (src.status = 'ready' AND src.kind = 'web')
          OR (src.status = 'indexing' AND src.job_started_at < now() - interval '5 minutes')) THEN
    RETURN '{"claimed": false}'::jsonb;
  END IF;
  DELETE FROM chunks c WHERE c.source_id = source AND c.version > src.version;
  SELECT coalesce(sum(s.byte_size), 0) INTO files FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE p.user_id = uid AND s.template_source_id IS NULL AND s.id <> source;
  IF files + coalesce(real_size, src.byte_size) > limit_value(user_plan(uid), 'file_bytes') THEN
    UPDATE sources s SET status = 'failed', byte_size = coalesce(real_size, s.byte_size), job_started_at = NULL,
                         meta = s.meta || '{"error": "no_storage"}'
    WHERE s.id = source;
    RETURN '{"claimed": false, "error": "no_storage"}'::jsonb;
  END IF;
  UPDATE sources s SET status = 'indexing', job_started_at = lease, byte_size = coalesce(real_size, s.byte_size),
                       meta = s.meta - 'error'
  WHERE s.id = source;
  RETURN jsonb_build_object('claimed', true, 'lease', lease, 'project_id', src.project_id, 'name', src.name,
                            'kind', src.kind);
END $$;

-- The source, locked, if this job still holds it; else raises, which stops the job. Internal.
CREATE FUNCTION tutor.leased_source(source uuid, lease timestamptz) RETURNS sources
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE src sources;
BEGIN
  SELECT s.* INTO src FROM sources s
  WHERE s.id = source AND s.status = 'indexing' AND s.job_started_at = lease FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'indexing job % no longer holds source %', lease, source; END IF;
  RETURN src;
END $$;

-- Whether the parsed source fits the user's knowledge base (§4.5.1 rule 3): the estimate is written into db_bytes,
-- under the per-user lock so parallel jobs can't overshoot. If it doesn't fit the source fails as too_big (false),
-- before anything is embedded.
CREATE FUNCTION tutor.reserve_source_bytes(source uuid, lease timestamptz, estimate bigint) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp
SET statement_timeout = '50s' AS $$
DECLARE uid uuid; used bigint;
BEGIN
  SELECT p.user_id INTO uid FROM sources s JOIN projects p ON p.id = s.project_id WHERE s.id = source;
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  PERFORM leased_source(source, lease);
  SELECT coalesce(sum(s.db_bytes), 0) INTO used FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE p.user_id = uid AND s.template_source_id IS NULL AND s.id <> source;
  IF used + estimate > limit_value(user_plan(uid), 'kb_bytes') THEN
    PERFORM fail_source(source, lease, 'too_big');
    RETURN false;
  END IF;
  UPDATE sources s SET db_bytes = estimate WHERE s.id = source;
  RETURN true;
END $$;

-- How many passages it staged: rows [{ord, section_key, url, node_path, section_path, chapter, page_start, page_end,
-- text, embedding}] written as the source's next version, which search doesn't see until commit_source_index.
CREATE FUNCTION tutor.stage_source_chunks(source uuid, lease timestamptz, passages jsonb) RETURNS int
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp
SET statement_timeout = '50s' AS $$
DECLARE src sources := leased_source(source, lease); n int;
BEGIN
  INSERT INTO chunks (source_id, version, ord, section_key, url, node_path, section_path, chapter, page_start,
                      page_end, text, embedding)
  SELECT source, src.version + 1, (r->>'ord')::int, r->>'section_key', r->>'url', r->>'node_path',
         r->>'section_path', r->>'chapter', (r->>'page_start')::int, (r->>'page_end')::int, r->>'text',
         (r->>'embedding')::vector
  FROM jsonb_array_elements(passages) r;
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END $$;

-- {"project_id", "busy": the project's sources still pending or indexing}: swaps the source to its staged version in
-- one transaction (§5.5): the older passages go, status ready, exact db_bytes, passages, indexed_at and `info`
-- (parse_mode) in meta.
CREATE FUNCTION tutor.commit_source_index(source uuid, lease timestamptz, info jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp
SET statement_timeout = '50s' AS $$
DECLARE src sources := leased_source(source, lease); n int; size bigint;
BEGIN
  DELETE FROM chunks c WHERE c.source_id = source AND c.version <> src.version + 1;
  SELECT count(*), coalesce(sum(pg_column_size(c.*)), 0) INTO n, size FROM chunks c WHERE c.source_id = source;
  UPDATE sources s SET version = src.version + 1, status = 'ready', job_started_at = NULL, db_bytes = size,
                       meta = (s.meta - 'error') || info
                              || jsonb_build_object('passages', n, 'indexed_at', now())
  WHERE s.id = source;
  RETURN jsonb_build_object('project_id', src.project_id,
    'busy', (SELECT count(*) FROM sources s
             WHERE s.project_id = src.project_id AND s.status IN ('pending', 'indexing')));
END $$;

-- Nothing: fails the source with a reason (meta.error) if this job still holds it; staged passages go and db_bytes
-- is the current version's again. A job that lost its lease changes nothing.
CREATE FUNCTION tutor.fail_source(source uuid, lease timestamptz, error text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp
SET statement_timeout = '50s' AS $$
DECLARE src sources;
BEGIN
  SELECT s.* INTO src FROM sources s
  WHERE s.id = source AND s.status = 'indexing' AND s.job_started_at = lease FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  DELETE FROM chunks c WHERE c.source_id = source AND c.version > src.version;
  UPDATE sources s SET status = 'failed', job_started_at = NULL, meta = s.meta || jsonb_build_object('error', error),
    db_bytes = (SELECT coalesce(sum(pg_column_size(c.*)), 0) FROM chunks c WHERE c.source_id = source)
  WHERE s.id = source;
END $$;

-- --- Links (step 6, §5.3) ---

-- Whether the link's snapshot fits the user's file storage (§4.5.1 rule 3: checked after fetching, before upload),
-- under the per-user lock. Fits: byte_size becomes the snapshot's size and, on the link's first index, the source is
-- named after the page title (trimmed to 200 characters, de-duplicated in the project like a browser insert); a
-- Refresh keeps the name. Doesn't fit: the source fails as no_storage (false).
CREATE FUNCTION tutor.record_snapshot(source uuid, lease timestamptz, size bigint, page_title text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp
SET statement_timeout = '50s' AS $$
DECLARE uid uuid; src sources; files bigint; base text := left(btrim(coalesce(page_title, '')), 200);
  new_name text; n int := 1;
BEGIN
  SELECT p.user_id INTO uid FROM sources s JOIN projects p ON p.id = s.project_id WHERE s.id = source;
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  src := leased_source(source, lease);
  SELECT coalesce(sum(s.byte_size), 0) INTO files FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE p.user_id = uid AND s.template_source_id IS NULL AND s.id <> source;
  IF size < 0 OR files + size > limit_value(user_plan(uid), 'file_bytes') THEN
    PERFORM fail_source(source, lease, 'no_storage');
    RETURN false;
  END IF;
  new_name := src.name;
  IF base <> '' AND NOT src.meta ? 'indexed_at' THEN
    new_name := base;
    WHILE EXISTS (SELECT FROM sources s WHERE s.project_id = src.project_id AND lower(s.name) = lower(new_name)
                    AND s.id <> source) LOOP
      n := n + 1;
      new_name := left(base, 190) || ' (' || n || ')';
    END LOOP;
  END IF;
  UPDATE sources s SET byte_size = size, name = new_name WHERE s.id = source;
  RETURN true;
END $$;

-- Nothing: replaces a user project's two starter prompts (§5.6); the agent validates them first.
CREATE FUNCTION tutor.set_starter_prompts(project uuid, prompts jsonb) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  UPDATE projects p SET starter_prompts = prompts
  WHERE p.id = project AND p.user_id IS NOT NULL AND jsonb_typeof(prompts) = 'array'
$$;

-- --- Learn mode (§5.9): the server's side ---

-- {"source_id", "source", "source_kind", "chapter", "outline": [section_path in reading order], "passages": [{node_path,
-- section_path, page_start, page_end, text, url}] in reading order, or null when the chapter is over 120,000 characters
-- (about 30,000 tokens: every lesson fits, a long book chapter doesn't, and each turn would pay for it)} of the user's
-- Learn chat, at the source's current version; NULL if it isn't one. "learn" and "words" are only for a server from
-- before Learn became a plain session.
CREATE FUNCTION tutor.learn_context(chat uuid, uid uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH l AS (
    SELECT s.id, s.name, s.kind, s.version, c.learn FROM chats c JOIN sources s ON s.id = c.learn_source_id
    WHERE c.id = chat AND c.user_id = uid AND c.kind = 'learn'
      AND EXISTS (SELECT FROM projects p WHERE p.id = c.project_id AND p.user_id = uid)
  ), k AS MATERIALIZED (
    SELECT k.ord, k.node_path, k.section_path, k.page_start, k.page_end, k.text, k.url FROM chunks k JOIN l
      ON k.source_id = l.id AND k.version = l.version
    WHERE l.learn->>'chapter' IS NULL OR k.chapter = l.learn->>'chapter'
  )
  SELECT jsonb_build_object('source_id', l.id, 'source', l.name, 'source_kind', l.kind,
    'chapter', l.learn->'chapter', 'learn', l.learn,
    'outline', (SELECT coalesce(jsonb_agg(o.section_path ORDER BY o.first), '[]')
                FROM (SELECT section_path, min(ord) AS first FROM k GROUP BY section_path) o),
    'words', (SELECT coalesce(sum(array_length(regexp_split_to_array(trim(text), '\s+'), 1)), 0) FROM k),
    'passages', CASE WHEN (SELECT coalesce(sum(length(text)), 0) FROM k) <= 120000 THEN
                  (SELECT coalesce(jsonb_agg(to_jsonb(k) - 'ord' ORDER BY ord), '[]') FROM k) END)
  FROM l
$$;

-- Whether it saved a Learn turn. Only for a server from before Learn became a plain session, which saves with
-- append_history: drop it once that server is gone.
CREATE FUNCTION tutor.save_learn_turn(chat uuid, uid uuid, expected_len int, messages jsonb, state jsonb,
                                      learn_state jsonb) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH saved AS (
    UPDATE chats c SET history = c.history || messages, turn_state = state, learn = learn_state, updated_at = now(),
                       busy_until = NULL
    WHERE c.id = chat AND c.user_id = uid AND c.kind = 'learn' AND jsonb_array_length(c.history) = expected_len
    RETURNING 1
  )
  SELECT count(*) = 1 FROM saved
$$;

-- Whether it started the user's Learn session over (Start over): empty conversation, the given fresh state, let go.
CREATE FUNCTION tutor.restart_learn(chat uuid, uid uuid, learn_state jsonb) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  WITH saved AS (
    UPDATE chats c SET history = '[]', turn_state = '{}', learn = learn_state, updated_at = now(), busy_until = NULL
    WHERE c.id = chat AND c.user_id = uid AND c.kind = 'learn'
    RETURNING 1
  )
  SELECT count(*) = 1 FROM saved
$$;

-- --- Learn mode: the browser's side (the caller is auth.uid()) ---

-- The Learn chat for one chapter of one of the caller's sources (own or starter, ready, not hidden): the existing
-- session for that chapter (any phase; goal_level then unchanged), else a new one in the diagnostic. `chapter` is a
-- PDF's top-level chapter and must be NULL for a web source (the lesson is the chapter). Under the per-user lock, so two
-- clicks can't create two. Only `chapter` in `learn` is read now; the rest is for a server from before Learn became a
-- plain session.
CREATE FUNCTION tutor.start_learn_session(source uuid, chapter text DEFAULT NULL, goal_level int DEFAULT 4)
RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE uid uuid := auth.uid(); ch text := start_learn_session.chapter; src record; existing uuid; created uuid;
BEGIN
  IF uid IS NULL THEN RAISE EXCEPTION 'unauthenticated'; END IF;
  IF goal_level IS NULL OR goal_level NOT IN (4, 5) THEN
    RAISE EXCEPTION 'goal_level must be 4 or 5' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  SELECT s.id, s.project_id, s.name, s.kind, s.version INTO src FROM sources s JOIN projects p ON p.id = s.project_id
  WHERE s.id = start_learn_session.source AND p.user_id = uid AND s.status = 'ready' AND s.hidden_at IS NULL;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'not one of your sources' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF (src.kind = 'web') <> (ch IS NULL) OR (ch IS NOT NULL AND NOT EXISTS (
       SELECT FROM chunks k WHERE k.source_id = src.id AND k.version = src.version AND k.chapter = ch)) THEN
    RAISE EXCEPTION 'no such chapter' USING ERRCODE = 'invalid_parameter_value';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended(uid::text, 0));
  SELECT c.id INTO existing FROM chats c
  WHERE c.user_id = uid AND c.kind = 'learn' AND c.learn_source_id = src.id
    AND c.learn->>'chapter' IS NOT DISTINCT FROM ch
  ORDER BY c.updated_at DESC LIMIT 1;
  IF existing IS NOT NULL THEN RETURN existing; END IF;
  INSERT INTO chats (user_id, project_id, title, kind, learn_source_id, learn)
  VALUES (uid, src.project_id, coalesce(ch, src.name), 'learn', src.id,
          jsonb_build_object('chapter', ch, 'goal_level', goal_level, 'phase', 'diagnostic', 'turn', 0,
                             'subskills', '[]'::jsonb, 'checks', '[]'::jsonb, 'events', '[]'::jsonb,
                             'question_open', false, 'hint_used', false, 'mastered_at', NULL, 'review', false,
                             'final_from', NULL, 'last_turn_at', NULL))
  RETURNING id INTO created;
  RETURN created;
END $$;

-- The Learn page's list for one of the caller's projects ([] for anyone else's): one row per chapter of each ready,
-- shown source (a web source is one chapter, NULL; a PDF has one per top-level chapter, in reading order), with the
-- caller's session for it if any: [{"source_id", "source", "kind", "collection", "sort_order", "chapter", "words",
-- "session": null | {"chat_id", "phase", "goal_level", "subskills": [{name, level, placed}], "updated_at"}}].
CREATE FUNCTION tutor.learn_chapters(project uuid) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object(
    'source_id', x.id, 'source', x.name, 'kind', x.kind, 'collection', x.collection, 'sort_order', x.sort_order,
    'chapter', x.chapter, 'words', x.words,
    'session', (SELECT jsonb_build_object('chat_id', c.id, 'phase', c.learn->'phase', 'goal_level', c.learn->'goal_level',
                  'updated_at', c.updated_at,
                  'subskills', (SELECT coalesce(jsonb_agg(jsonb_build_object('name', e->'name',
                                  'level', coalesce(e->'level', '0'), 'placed', coalesce(e->'placed', 'false'))), '[]')
                                FROM jsonb_array_elements(c.learn->'subskills') e))
                FROM chats c
                WHERE c.user_id = auth.uid() AND c.kind = 'learn' AND c.learn_source_id = x.id
                  AND c.learn->>'chapter' IS NOT DISTINCT FROM x.chapter
                ORDER BY c.updated_at DESC LIMIT 1))
    ORDER BY x.collection NULLS LAST, x.sort_order NULLS LAST, x.name, x.first), '[]')
  FROM (SELECT s.id, s.name, s.kind, s.meta->>'collection' AS collection, (s.meta->>'sort_order')::int AS sort_order,
               CASE WHEN s.kind = 'pdf' THEN k.chapter END AS chapter, min(k.ord) AS first,
               sum(array_length(regexp_split_to_array(trim(k.text), '\s+'), 1)) AS words
        FROM sources s JOIN projects p ON p.id = s.project_id
        JOIN chunks k ON k.source_id = s.id AND k.version = s.version
        WHERE s.project_id = learn_chapters.project AND p.user_id = auth.uid() AND s.status = 'ready'
          AND s.hidden_at IS NULL
        GROUP BY s.id, CASE WHEN s.kind = 'pdf' THEN k.chapter END) x
$$;

-- Adds an email to the waitlist: the one function a signed-out visitor may call. Joining twice changes nothing and
-- says nothing, so it can't be used to find out who is on the list or has an account.
-- ponytail: no CAPTCHA or per-visitor limit, only a cap on the table; put it behind an Edge Function that checks
-- Turnstile if someone fills it with junk.
CREATE FUNCTION tutor.join_waitlist(address text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = tutor, extensions, public, pg_temp AS $$
DECLARE clean text := lower(btrim(address));
BEGIN
  IF clean IS NULL OR length(clean) > 254 OR clean !~ '^[^@[:space:]]+@[^@[:space:]]+[.][^@[:space:]]+$' THEN
    RAISE EXCEPTION 'Enter a valid email address.';
  END IF;
  IF (SELECT count(*) FROM waitlist) >= 10000 THEN
    RAISE EXCEPTION 'The waitlist is full right now. Please try again later.';
  END IF;
  INSERT INTO waitlist (email) VALUES (clean) ON CONFLICT DO NOTHING;
END $$;

-- Least privilege: Postgres grants EXECUTE to PUBLIC by default, and the browser's roles (anon, authenticated) can
-- reach schema tutor; a SECURITY DEFINER function they could call would read anyone's chats. Only tutor_agent (the
-- server's JWT role, switched to by PostgREST's `authenticator`) may execute them.
DO $$ BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'tutor_agent') THEN CREATE ROLE tutor_agent NOLOGIN; END IF;
  IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'authenticator') THEN GRANT tutor_agent TO authenticator; END IF;
  -- Supabase's own; plain Postgres (tests) gets a stand-in so the clean-up grants below apply.
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'service_role') THEN CREATE ROLE service_role NOLOGIN; END IF;
END $$;
GRANT USAGE ON SCHEMA tutor TO service_role;
GRANT USAGE ON SCHEMA tutor TO tutor_agent;
-- search_candidates takes a `vector`, and PostgREST casts arguments as the caller: tutor_agent needs USAGE on the
-- type's schema (Supabase: `extensions`, which PUBLIC can't use; plain Postgres: `public`).
DO $$ BEGIN
  EXECUTE format('GRANT USAGE ON SCHEMA %I TO tutor_agent',
    (SELECT n.nspname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace WHERE t.typname = 'vector'));
END $$;
-- Every function in the schema, so one made by hand (say in the SQL editor) loses it at the next migrate.
-- ponytail: until then it has PUBLIC's EXECUTE. Postgres can't revoke that default for one schema (per-schema
-- default privileges only add), only database-wide for the creating role, which would reach other agents' functions.
REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA tutor FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION tutor.catalog TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.search_candidates TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.mastery TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.quiz_material TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.section_ref TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.record_attempt TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.claim_chat TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.release_chat TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.append_history TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.begin_turn TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.finish_turn TO tutor_agent;
-- The browser's functions, one line each. copy_template, touch_activity, capacity_paused, user_plan, limit_value,
-- allowance, use_allowance and allowed_templates are internal: no one's.
GRANT EXECUTE ON FUNCTION tutor.ensure_starter_projects TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.start_from_template TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.hide_source TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.restore_starter_sources TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.my_usage TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.delete_my_account TO authenticated;
-- The clean-up job's (tutor-cleanup, service_role).
GRANT EXECUTE ON FUNCTION tutor.cleanup_accounts TO service_role;
GRANT EXECUTE ON FUNCTION tutor.cleanup_files TO service_role;
GRANT EXECUTE ON FUNCTION tutor.fail_stuck_sources TO service_role;
GRANT EXECUTE ON FUNCTION tutor.capacity_usage TO service_role;
-- Step 5: uploads. can_add_source, expire_pending, mb_left and leased_source are internal: no one's.
GRANT EXECUTE ON FUNCTION tutor.create_project TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.claim_source TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.reserve_source_bytes TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.stage_source_chunks TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.commit_source_index TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.fail_source TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.set_starter_prompts TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.record_snapshot TO tutor_agent;
-- Learn mode (step 4): the server's three, the browser's two.
GRANT EXECUTE ON FUNCTION tutor.learn_context TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.save_learn_turn TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.restart_learn TO tutor_agent;
GRANT EXECUTE ON FUNCTION tutor.start_learn_session TO authenticated;
GRANT EXECUTE ON FUNCTION tutor.learn_chapters TO authenticated;
-- Signed-out visitors: the waitlist, and nothing else.
GRANT EXECUTE ON FUNCTION tutor.join_waitlist TO anon;
