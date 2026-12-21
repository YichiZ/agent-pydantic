# Tutor on the Web Implementation Plan

**Goal:** A signed-in web app where several people chat with the tutor per project and resume chats, with the agent in
a Daytona sandbox woken by Supabase Edge Functions.

**Architecture:** Supabase holds everything (schema `tutor` + Supabase Auth). The browser reads projects, chats and
messages straight from Supabase under row-level security, and sends each message to the `tutor-turn` Edge Function,
which forwards it to a small FastAPI server around the existing Pydantic AI agent; `tutor-wake` starts the sandbox
first. The front end is a Vite app with shadcn AI Elements, deployed on Amplify from GitHub.

**Tech Stack:** Python 3.13, Pydantic AI, psycopg 3, FastAPI + uvicorn (already installed); Deno 2 Edge Functions
(Supabase CLI 2.90); Vite + React + TypeScript + Tailwind + shadcn CLI + supabase-js, npm, vitest; Daytona; AWS
Amplify.

**Spec:** [2026-12-18-tutor-web-design.md](2026-12-18-tutor-web-design.md)

## Global Constraints

- One agent codebase: the server imports `agents.tutor.agent.study_agent`; the tutor's prompt and tools do not change.
- No secret reaches the browser: the browser has only `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY`.
- Sandbox env: `OPENAI_API_KEY`, `DATABASE_URL`, `TUTOR_SECRET`, `TUTOR_CHAT_MODEL`. Edge Function secrets:
  `DAYTONA_API_KEY`, `DAYTONA_SANDBOX_ID`, `TUTOR_SECRET`, optional `AGENT_URL` (local dev: skip Daytona).
- `TUTOR_CHAT_MODEL` default `openai-codex:gpt-6.1-terra` (CLI and evals unchanged).
- Shared secret header name: `X-Tutor-Secret`. Agent endpoints: `GET /health` → 200 `{"ok": true}`;
  `POST /turn {user_id, chat_id, text}` → `{"reply": str, "chat_id": str}`.
- Edge Functions: `tutor-turn` (POST `{chat_id, text}`), `tutor-wake` (POST `{}` → `{woke: bool}`, health poll timeout
  120 s). `tutor-turn` returns 503 `{"error": "asleep"}` when the agent is unreachable; the browser calls `tutor-wake`
  and retries once. Errors are `{"error": "<one line>"}`.
- `chats.history` = `ModelMessagesTypeAdapter.dump_json(...)` of the full message list; only the agent writes it.
- Chat title: first question, cut to 60 characters (word boundary, "…"). New chats are inserted by the browser on
  first send with `history = '[]'`.
- Accounts are Supabase Auth users; created by the owner in the dashboard; sign-ups off. Email + password only.
- Front end lives in `web/tutor/` (own `package.json`, npm). Edge Functions in `supabase/functions/`.
- Paid course text never in git, tests or logs: tests use invented text.
- Live and paid steps (Supabase changes, OpenAI API calls, Daytona, Amplify) are marked **[live]**; ask the user before
  each one.

## Review Focus

1. A turn for a chat id that belongs to another user → 404, nothing read or written (Task 3 test).
2. Two sends to the same chat at once → processed one after the other, both turns in history (Task 3 test).
3. A signed-in user querying another user's chats, chat_messages or attempts through PostgREST → no rows (Task 2 RLS
   test).
4. The sandbox asleep when a message is sent → one wake + one retry, not an error and not an endless loop (Task 6 test).
5. An agent turn that fails (model error) → history unchanged, error line shown, typed text kept (Tasks 3 and 6 tests).

---

### Task 1: Per-user quiz data and configurable model

**Files:**
- Modify: `agents/tutor/db.py` (SCHEMA, `record_attempt`, `mastery`, `pick_section`, `CHAT_MODEL`, new `user_id_for`)
- Modify: `agents/tutor/agent.py` (`Deps`, `start_quiz`, `record_grade`)
- Modify: `agents/tutor/cli.py` (`--user` on `chat`, `progress`), `agents/tutor/evals.py` (`--user`)
- Modify: `agents/tutor/tests/conftest.py` (auth stub), tests that build `Deps` or call these functions
- Test: `agents/tutor/tests/test_db.py`, `test_agent.py`, `test_cli.py`

**Interfaces:**
- Produces: `db.CHAT_MODEL = os.environ.get("TUTOR_CHAT_MODEL", "openai-codex:gpt-6.1-terra")`;
  `db.user_id_for(conn, email: str) -> uuid.UUID` (ValueError "no user <email>");
  `record_attempt(conn, user_id, chat_id: uuid.UUID | None, source_id, section_key, section_path, question,
  user_answer, score, feedback) -> None`; `mastery(conn, project_id, user_id)`;
  `pick_section(conn, project_id, user_id, scope, rng, chapter=None)`;
  `Deps(conn, rng, project_id, user_id: uuid.UUID, chat_id: uuid.UUID | None = None)`.
- Produces (tests): conftest fixture `user(conn, email="a@test") -> uuid.UUID` inserting into `auth.users`.

- [ ] **Step 1: Auth stub in the test DB.** In `conftest.conn`, before `reset_schema`, create (if missing) schema `auth`,
  `auth.users (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), email text UNIQUE)`, roles `anon` and `authenticated`
  (NOLOGIN), and `auth.uid()` returning `nullif(current_setting('request.jwt.claims', true), '')::jsonb->>'sub'`
  cast to uuid — the same shapes Supabase has. Add the `user` fixture.
- [ ] **Step 2: Failing tests.**
  `test_mastery_is_per_user`: user A scores 2 on a section, user B nothing → `mastery(conn, pid, A)[s] == 2.0`,
  `mastery(conn, pid, B)[s] is None`. `test_pick_section_ignores_other_users`: B's attempts don't change A's weights
  (seeded rng, same pick as with no attempts). `test_record_grade_files_user_and_chat`: a `record_grade` call with
  `Deps(..., user_id=A, chat_id=None)` stores `user_id = A`. `test_chat_model_from_env`: reload with
  `TUTOR_CHAT_MODEL=openai:x` → `db.CHAT_MODEL == "openai:x"`. `test_progress_requires_user`: `progress` without
  `--user` exits 1 with one line naming `--user`; with an unknown email, one line "no user …".
- [ ] **Step 3: Run** `uv run pytest agents/tutor -q` → the new tests fail.
- [ ] **Step 4: Implement.** SCHEMA: `attempts` gains `user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE`
  and `chat_id uuid` (FK added in Task 2 once `chats` exists). All mastery/attempt SQL filters by `user_id`. CLI:
  `chat` and `progress` take required `--user EMAIL`; evals take `--user` (default env `TUTOR_EVAL_USER`, one-line
  error when missing). The `ensure_vector` / `init_db` order is unchanged.
- [ ] **Step 5: Run** `uv run pytest agents/tutor -q` and `uv run ruff check agents/tutor` → all pass.
- [ ] **Step 6: Commit** `feat: tutor quiz data per user; model from TUTOR_CHAT_MODEL`.

### Task 2: Chats, the messages view and row-level security

**Files:**
- Modify: `agents/tutor/db.py` (SCHEMA: `chats`, `chat_messages`, FK `attempts.chat_id`, RLS + grants; `Chat`,
  `load_chat`, `save_history`)
- Test: `agents/tutor/tests/test_chats.py`

**Interfaces:**
- Consumes: Task 1 auth stub and `user` fixture.
- Produces: `@dataclass(frozen=True) Chat(id, user_id, project_id, title, history: list[ModelMessage])`;
  `db.load_chat(conn, chat_id, user_id) -> Chat | None` (locks the row `FOR UPDATE`; caller holds a transaction);
  `db.save_history(conn, chat_id, messages: list[ModelMessage]) -> None` (sets `updated_at = now()`).

- [ ] **Step 1: Failing tests.**
  `test_chat_messages_view_extracts_text`: a history from a FunctionModel run with one tool call (user "Q1", tool call,
  tool return, text "A1", then user "Q2", text "A2"), saved with `save_history` → `SELECT role, text FROM chat_messages
  WHERE chat_id = … ORDER BY ord` == `[("user","Q1"),("assistant","A1"),("user","Q2"),("assistant","A2")]`.
  `test_load_chat_checks_owner`: `load_chat(conn, chat, other_user) is None`.
  `test_rls_hides_other_users_rows`: as role `authenticated` with `request.jwt.claims = {"sub": B}` (`SET LOCAL`
  in a transaction), `select count(*)` from `chats`, `chat_messages`, `attempts` for A's rows → 0; `projects` → 1;
  `select` on `chunks` → permission denied. `test_browser_cannot_write_history`: as B, `update chats set history = …`
  on B's own chat → permission denied (column grant on `title` only); insert with `user_id = A` → RLS violation.
  `test_deleting_chat_keeps_attempts`: attempt with `chat_id` survives chat delete with `chat_id` NULL.
- [ ] **Step 2: Run** `uv run pytest agents/tutor/tests/test_chats.py -q` → fail.
- [ ] **Step 3: Implement** the spec's `chats` table and `chat_messages` view (`security_invoker = true`; `ord` =
  position of the part across the history; requests with `part_kind = 'user-prompt'` → `user`, responses with
  `part_kind = 'text'` → `assistant`; string `content` only). RLS and grants exactly as the spec's table: `GRANT USAGE
  ON SCHEMA tutor TO authenticated`; select on `projects`; select/insert/delete + `UPDATE (title)` on `chats` with
  `user_id = auth.uid()` policies (insert `WITH CHECK (user_id = auth.uid() AND history = '[]')`); select on
  `chat_messages`; select own on `attempts`; nothing on `sources`/`chunks`. All idempotent (`IF NOT EXISTS`,
  `DROP POLICY IF EXISTS` + `CREATE POLICY`).
- [ ] **Step 4: Run** `uv run pytest agents/tutor -q` → pass. **Step 5: Commit** `feat: tutor chats with RLS`.

### Task 3: Agent server

**Files:**
- Create: `agents/tutor/server.py`
- Modify: `agents/tutor/cli.py` (`serve --host 0.0.0.0 --port 8000`)
- Test: `agents/tutor/tests/test_server.py`

**Interfaces:**
- Consumes: `db.load_chat`, `db.save_history`, `Deps(..., user_id, chat_id)`, `study_agent()`.
- Produces: `server.app` (FastAPI) with the Global Constraints endpoints; `TurnIn(user_id: UUID, chat_id: UUID,
  text: str = Field(min_length=1, max_length=4000))`.

- [ ] **Step 1: Failing tests** (FastAPI `TestClient`, `study_agent().override(model=FunctionModel(...))`, test DB):
  `test_health`; `test_turn_requires_secret` (missing/wrong header → 401, no DB access);
  `test_turn_unknown_or_foreign_chat_404` (Review Focus 1: nothing written);
  `test_turn_appends_history_and_returns_reply` (two turns → history has both, reply is the model text, `updated_at`
  moved); `test_concurrent_turns_serialize` (Review Focus 2: two threads posting to one chat → 4 user/assistant
  messages in order, none lost); `test_model_error_leaves_history` (Review Focus 5: model raises → 502
  `{"error": …}` one line, history unchanged); `test_quiz_attempt_gets_user_and_chat` (a `record_grade` in a turn
  stores the request's `user_id` and `chat_id`).
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** One psycopg connection per request
  (`db.connect()`), the whole turn inside `with conn.transaction():` so the `FOR UPDATE` lock spans load → run → save.
  `TUTOR_SECRET` unset at startup → refuse to start with one line. Map exceptions to one-line JSON errors as the CLI
  does (`_turn_failed`'s wording).
- [ ] **Step 4: Run** `uv run pytest agents/tutor -q` → pass. **Step 5: Commit** `feat: tutor agent server`.

### Task 4: Edge Functions

**Files:**
- Create: `supabase/config.toml` (from `supabase init`, functions only), `supabase/functions/_shared/agent.ts`,
  `supabase/functions/tutor-turn/index.ts`, `supabase/functions/tutor-wake/index.ts`,
  `supabase/functions/_shared/agent_test.ts`

**Interfaces:**
- Consumes: agent endpoints (Global Constraints).
- Produces: `agentBase(env): Promise<{url: string, headers: Record<string,string>}>` (local `AGENT_URL`, else Daytona
  preview URL + token for port 8000); `wake(env, fetch, sleep): Promise<{woke: boolean}>`;
  `turn(env, fetch, userId, body): Promise<Response>`. `fetch` and `sleep` injected for tests.

- [ ] **Step 1: Failing Deno tests** (`deno test supabase/functions`), fetch mocked:
  wake with `AGENT_URL` → one health call, `{woke:false}`; Daytona state `started` → `{woke:false}`, no start call;
  `stopped` → start call, polls health until 200, `{woke:true}`; `archived` → same as stopped; health never 200 within
  timeout → error "the tutor didn't wake up"; turn forwards `{user_id, chat_id, text}` with `X-Tutor-Secret`; agent
  connection refused → 503 `{"error":"asleep"}`; agent 404/502 passed through with its `error`; body without
  `chat_id` or `text` → 400.
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** User id from the verified JWT (`verify_jwt` on, read `sub` via
  `supabase.auth.getUser(token)`). Daytona calls: verify endpoint names against
  https://www.daytona.io/docs (sandbox get/start, preview URL) before writing them; CORS headers for the browser
  origin (`*` locally, the Amplify domain later via env `ALLOWED_ORIGIN`).
- [ ] **Step 4: Run** `deno test supabase/functions` → pass. **Step 5: Commit** `feat: tutor edge functions`.

### Task 5: Front end — sign in, projects, chat list

**Files:**
- Create: `web/tutor/` (Vite React TS template, Tailwind, `shadcn init`), `src/lib/supabase.ts`, `src/lib/chats.ts`,
  `src/pages/SignIn.tsx`, `src/App.tsx`, `src/components/ChatList.tsx`, `src/lib/chats.test.ts`, `.env.example`

**Interfaces:**
- Produces: `chatTitle(text: string): string` (Global Constraints rule); `listChats(projectId)`,
  `createChat(projectId, title)`, `renameChat(id, title)`, `deleteChat(id)`, `listMessages(chatId)` (from
  `chat_messages`), all via `supabase.schema('tutor')`.

- [ ] **Step 1: Failing vitest tests** for `chatTitle` (short text unchanged; 61+ chars cut at a word boundary ≤ 60 +
  "…"; whitespace collapsed) and for `listChats` ordering/filters against a mocked supabase client.
- [ ] **Step 2: Run** `npm test` in `web/tutor` → fail. **Step 3: Implement.** Sign-in page (email + password,
  `signInWithPassword`, one-line error); signed-in layout per the spec sketch: project select (last choice in
  localStorage), chat list newest first with rename/delete, sign out. No sign-up link.
- [ ] **Step 4: Run** `npm test && npm run build` → pass. **Step 5: Commit** `feat: tutor web sign-in and chat list`.

### Task 6: Front end — chat pane

**Files:**
- Create: `src/components/ChatPane.tsx`, `src/lib/send.ts`, `src/lib/send.test.ts`
- Modify: `src/App.tsx`

**Interfaces:**
- Consumes: Task 4 functions' HTTP contract; Task 5 `createChat`, `listMessages`, `chatTitle`.
- Produces: `sendMessage({chatId, projectId, text}, deps) → Promise<{chatId, reply}>` — creates the chat when
  `chatId` is null, calls `tutor-turn`, on 503 `asleep` calls `tutor-wake` then retries exactly once.

- [ ] **Step 1: Failing vitest tests** for `send.ts`: new chat created with `chatTitle(text)` before the turn;
  503 asleep → wake → retry once → reply (Review Focus 4); second 503 → error, no third call; error response → throws
  with the one-line message (Review Focus 5).
- [ ] **Step 2: Run** → fail. **Step 3: Implement.** Add AI Elements with the shadcn CLI
  (`message-scroller message bubble input-group` per the docs page; prompt input). Pane shows `listMessages`, a
  pending bubble while waiting, "Waking up the tutor…" while `tutor-wake` runs, Markdown replies (`react-markdown`),
  one-line error with the typed text restored. Opening a chat calls `tutor-wake` in the background (pre-warm).
- [ ] **Step 4: Run** `npm test && npm run build` → pass. **Step 5: Commit** `feat: tutor web chat pane`.

### Task 7: [live] Local end-to-end on the shared Supabase

- [ ] **Step 1 [live, ask]:** apply the schema to Supabase (`uv run python -m agents tutor project list` runs
  `init_db`). User: add `tutor` to the API's exposed schemas, create two test users in the dashboard, turn sign-ups
  off, put anon key and URL in `web/tutor/.env.local`.
- [ ] **Step 2:** run `TUTOR_SECRET=… TUTOR_CHAT_MODEL=openai-codex:gpt-6.1-terra uv run python -m agents tutor serve`;
  `supabase functions serve --env-file <file with TUTOR_SECRET, AGENT_URL=http://host.docker.internal:8000>`;
  `npm run dev`.
- [ ] **Step 3:** In Claude in Chrome: sign in as user 1, pick "Agentic system design", ask, get a cited reply; open a
  second chat; reload and resume the first; quiz once and see the attempt; sign in as user 2 → sees neither chat.
- [ ] **Step 4 [live, ask, paid]:** model gate — judged eval with `TUTOR_CHAT_MODEL=openai:<candidate>` for the
  cheapest candidates until one passes (score ≥ 0.84, both `not_covered` declined); record accuracy, time, cost per
  candidate in the README. **Step 5: Commit** `docs: tutor web local run and model choice`.

### Task 8: [live] Daytona

- [ ] **Step 1:** Write `agents/tutor/deploy/daytona.md` + `agents/tutor/deploy/start.sh` (install with `uv sync`,
  run `serve` on port 8000). How the code gets into the sandbox and how it starts: per Daytona docs (snapshot or clone).
- [ ] **Step 2 [live, ask]:** create the sandbox with the sandbox env (Global Constraints) and auto-stop 15 min; check
  it reaches Supabase :5432 and api.openai.com; `supabase secrets set` the Edge Function secrets;
  `supabase functions deploy tutor-turn tutor-wake`.
- [ ] **Step 3:** stop the sandbox; send a message from the local front end against the deployed functions; record
  cold-start time (wake) and turn time in the README. **Step 4: Commit** `docs: tutor on Daytona`.

### Task 9: [live] Amplify

- [ ] **Step 1:** `web/tutor/amplify.yml` (npm ci, npm run build, artifacts `dist`); README section.
- [ ] **Step 2 [live, ask]:** after `feat/book-study-projects` and this branch merge to `main` (user's OK), the user
  connects Amplify to `YichiZ/agent-pydantic`, app root `web/tutor`, branch `main`, env `VITE_SUPABASE_URL`,
  `VITE_SUPABASE_ANON_KEY`; set `ALLOWED_ORIGIN` on the Edge Functions to the Amplify domain and add it to Supabase
  Auth's site URL.
- [ ] **Step 3:** In Chrome, repeat Task 7 Step 3 on the Amplify URL. **Step 4: Commit** `docs: tutor web deployed`.
