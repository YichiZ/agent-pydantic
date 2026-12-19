# Tutor on the web — design

Date: 2026-12-18. Builds on `agents/tutor/` (branch `feat/book-study-projects`: projects, sources, Supabase schema
`tutor`, UUID ids).

## Intent

The tutor is an interview-prep study bot: pick a project (a book, Hello Interview's Agentic System Design track),
ask questions answered from those sources with citations, and get quizzed on weak sections. Today it is a CLI on one
Mac. The user wants it on a website that several people can use, each with their own chats and quiz progress, without
paying for a server that runs while nobody is chatting.

## Goals

- A web app: sign in, pick a project, start a chat, keep several chats per project, come back to any of them.
- Several people, each seeing only their own chats and their own quiz progress (mastery). Projects and sources are
  shared.
- The agent sleeps when idle and wakes on the next message.
- Test the whole thing locally first, then move the agent to Daytona, then the front end to AWS Amplify.

## Non-goals

- Streaming replies (one request, one reply).
- Creating projects or ingesting/capturing sources from the web app (stays in the CLI).
- Open sign-up, password reset by email, social login.
- Mobile app; offline use; sharing a chat with another person.

## Anti-goals (would be a failure even if it works)

- Any secret (OpenAI key, database URL, Daytona API key, shared secret) reaching the browser.
- Anyone without an account reading source text: the paid Hello Interview material must not become public.
- One person's chats or quiz attempts visible to, or influencing the quiz picks of, another person.
- The web agent diverging from the agent the Python evals test (one agent codebase).

## Decisions made with the user

- **Hosting: approach A.** Agent in a Daytona sandbox that auto-stops; a Supabase Edge Function receives each message,
  wakes the sandbox through Daytona's API when stopped, and forwards the message. Daytona hosts only the agent.
- **Front end:** Vite + React + Tailwind with shadcn AI Elements chat components
  (https://ui.shadcn.com/docs/ai-elements/base/chat), hosted on AWS Amplify (us-east-1) once local works, connected to GitHub (`YichiZ/agent-pydantic`, app root
  `web/tutor/`, branch `main`; rebuilds on push). The user approves the GitHub connection in the AWS console.
- **Login:** Supabase Auth, email + password. Accounts are Supabase Auth users (`auth.users`); no account table of
  ours. Accounts are created by the owner in the Supabase dashboard; public sign-ups off.
- **Model:** an OpenAI API key in the sandbox (budget cap set in OpenAI's dashboard), not the Codex login.
- **Chat storage: one jsonb per chat** — `chats.history` holds the agent's full Pydantic AI message list.
- Each chat belongs to one user and one project.
- Browser testing with Claude in Chrome.

## Approaches considered

| | How | Trade-off | Picked |
|---|---|---|---|
| A | Daytona sandbox + Supabase Edge Function that wakes it | Python agent unchanged; costs disk only while asleep; we write and own the wake-up logic; cold start = sandbox start + Python boot | **yes (user)** |
| B | Scale-to-zero host that wakes on request (Modal, Fly.io), one Python service | No wake-up code; new platform account | no |
| C | Rewrite the agent in TypeScript inside the Edge Function | No sandbox or cold start; two codebases, evals no longer test the web agent | no |

Chat storage: rows per message + raw turn (A), one jsonb per chat (B, **picked**), plain text only (C, loses tool
results on resume).

## Data model (schema `tutor`)

Unchanged, shared: `projects`, `sources`, `chunks`.

Changed:

```sql
attempts: + user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE
          + chat_id uuid REFERENCES chats ON DELETE SET NULL      -- null for CLI attempts
```

New:

```sql
CREATE TABLE chats (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid NOT NULL REFERENCES auth.users ON DELETE CASCADE,
  project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE,
  title text NOT NULL,                       -- first question, cut to ~60 chars; renameable
  history jsonb NOT NULL DEFAULT '[]',       -- Pydantic AI ModelMessagesTypeAdapter JSON, full list
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());

-- user/assistant text only, in order, for the UI; security_invoker so RLS on chats applies
CREATE VIEW chat_messages WITH (security_invoker = true) AS ...  -- (chat_id, ord, role, text)
```

`chat_messages` extracts `user-prompt` parts of requests (role `user`) and `text` parts of responses (role
`assistant`) from `history`. The exact JSON shape is whatever `ModelMessagesTypeAdapter.dump_json` produces for the
installed Pydantic AI; a test pins it.

Row-level security (browser, role `authenticated`):

| Table | Policy |
|---|---|
| projects | select: any signed-in user (id, name only needed) |
| chats | select/insert/update(title)/delete where `user_id = auth.uid()`; insert must set own user_id and `history = '[]'`; browser cannot update `history` |
| chat_messages | via chats' policy (security_invoker) |
| attempts | select own (`user_id = auth.uid()`); no browser writes |
| sources, chunks | no browser access |

The agent connects with `DATABASE_URL` (bypasses RLS) and enforces ownership itself. `tutor` must be added to the
Supabase API's exposed schemas, with grants for `authenticated` matching the table above. Existing attempts in
Supabase: none, so `user_id NOT NULL` needs no backfill.

Migration (builder's call, recorded): applied straight to the shared Supabase database. Nothing on `main` uses the
`tutor` schema yet (the projects branch is unmerged), so `user_id NOT NULL` breaks no running code; this branch and
`feat/book-study-projects` merge together.

Code impact: `pick_section`, `mastery`, `record_attempt`, `progress` take a `user_id`; `Deps` gains `user_id` and
`chat_id`. The CLI's `chat`, `progress` and evals get `--user <email>` (looked up in `auth.users`); CLI chats stay in
memory, not in `chats`. Evals use a dedicated eval user. The tutor's prompt and tools do not change.

## Request flow

```
Browser ── supabase-js (anon key + user session) ──► Supabase: projects, chats, chat_messages, attempts (RLS)
   │  send: POST /functions/v1/tutor-turn  {chat_id, text}  Authorization: Bearer <user access token>
   ▼
Edge Function tutor-turn (Deno)
   1. verify JWT → user_id (Supabase's built-in verify_jwt)
   2. POST {user_id, chat_id, text} to the agent's /turn with header X-Tutor-Secret (+ Daytona preview token)
   3. return the agent's JSON to the browser; map errors to {error: "<one line>"} with a status
   (if the sandbox is not running: 503 {error: "asleep"}; the browser calls tutor-wake and retries once)

Edge Function tutor-wake (Deno) — separate call, so a cold start and a turn never share one request
   (Supabase cuts a request off at ~150 s):
   1. verify JWT
   2. if AGENT_URL is set (local dev): GET its /health and return. Else Daytona API: get sandbox state; if stopped
      or archived, start; poll GET /health until 200 (timeout 120 s); return {woke: true|false}
   The browser calls it when a chat is opened (pre-warm: the sandbox is usually awake before the first message)
   and before a send if the last wake was > 10 min ago.
   ▼
Agent server in the sandbox (Python, same repo, e.g. `python -m agents tutor serve --port 8000`)
   GET  /health → 200
   POST /turn {user_id, chat_id, text} → {reply, chat_id}
     - 401 unless X-Tutor-Secret matches; 404 unless chat exists AND chat.user_id = user_id
     - history = chat.history; run study_agent with Deps(conn, rng, chat.project_id, user_id, chat_id)
     - save result.all_messages() to chats.history, bump updated_at (title already set at creation)
     - one turn at a time per chat (row lock: SELECT ... FOR UPDATE) so two tabs don't interleave
```

Secrets: sandbox env — `OPENAI_API_KEY`, `DATABASE_URL`, `TUTOR_SECRET`, `TUTOR_CHAT_MODEL`. Edge Function secrets —
`DAYTONA_API_KEY`, `DAYTONA_SANDBOX_ID`, `TUTOR_SECRET`, optional `AGENT_URL`. Browser — Supabase URL and anon key only.

Model: `CHAT_MODEL` becomes configurable (`TUTOR_CHAT_MODEL`, default the current Codex model) so the CLI and evals keep
using Codex and the sandbox uses `openai:<model>`. Model choice (my call, user may override): the cheapest current
OpenAI model that passes the gate — judged eval (`evals-agentic.json`) score within 0.05 of Codex's 0.89 and both
`not_covered` cases declined. Record accuracy, time and cost per candidate in the README.

Sandbox: auto-stop after 15 idle minutes (Daytona default). Auto-archive default (7 days stopped) — note that waking
an archived sandbox is slower. The server starts on sandbox start (entrypoint or Daytona start command — builder
verifies which Daytona supports).

## Front end

```
┌ Tutor ─────────────── [project ▾ Agentic system design]  you@x.com  Sign out ┐
│ + New chat         │                                                         │
│ ▸ How does RAG ... │   you: How does reranking change ...                    │
│   Delivery fram... │   tutor: The course says ... [Hello Interview › RAG ›…] │
│   ...              │                                                         │
│                    │   ( Waking up the tutor… )                              │
│                    │  [ Ask about Agentic system design…          ] [Send]   │
└────────────────────┴─────────────────────────────────────────────────────────┘
```

- Sign-in page (email + password) → project picker (remembers last project) → chat list for that project (newest
  first) + chat pane.
- New chat: created on first send (title = first question), so empty chats are not stored.
- Rename and delete a chat from the list.
- Messages render Markdown; citations show as text, web citations as links.
- While waiting: a pending bubble; while tutor-wake is starting the sandbox, show "Waking up the tutor…".
- Errors: one line in the chat ("The tutor didn't answer: …, try again"); the typed text is kept.
- Built with Vite + React + TypeScript + Tailwind, shadcn components added with the shadcn CLI, supabase-js for auth
  and reads. Lives in `web/tutor/` at the repo root (own package.json).

## Testing

- Python: unit tests for the server (`/turn` auth, ownership, history save, row lock) and the user-scoped db functions
  against the local Docker test DB; existing tests updated for `user_id`.
- SQL: a test that RLS hides another user's chats/attempts (two test users, `set role authenticated` +
  `request.jwt.claims`).
- Edge Function: Deno tests with Daytona and the agent mocked (stopped → start → health → forward; errors).
- Local end-to-end: Vite dev server + `supabase functions serve` with `AGENT_URL=http://localhost:8000` + local agent
  server against the real Supabase DB; clicked through in Chrome (sign in, new chat, resume, second user can't see it).
- Then Daytona (wake from stopped, measure cold start), then Amplify.
- Judged eval re-run on candidate API models before the site uses one (gate above; accuracy, time, cost in the README).

## Left to the builder

- Agent server framework (stdlib, Starlette or FastAPI — whatever is already installed or smallest).
- How the sandbox is created and the code gets into it (snapshot/image vs git clone on start), and the start command.
- Polling interval and exact timeouts; Daytona SDK vs REST from Deno.
- Chat title truncation, empty-state copy, styling.
- Amplify build settings (Vite build to `dist`, env vars for Supabase URL and anon key).
