# tutor

(Formerly `book_study`.)

A study partner for the material you're preparing from: your own PDF books and web pages. It runs as a web app,
live at https://www.lifeopsapp.com, and as a terminal CLI. Material is grouped into **projects** (one
per area of prep), each with its own **Knowledge Base** of **sources** (a PDF book, a web link, a captured web
course). Every project belongs to one user; nothing is shared between users. In a project it talks a topic through,
citing what it takes from that project's sources (`[Source › section path, p. N]` for a PDF, `[Source › section
path](url)` for a web page) and going beyond them when that helps, and quizzes you one question at a time, favouring
the sections you know least across all the project's sources.

In the web app:

- **Projects and the Knowledge Base.** A new account starts with its own copy of the *Agentic System Design* course
  (Hello Interview's lessons; below). Add PDFs and web links to any project: the `tutor-index` Edge Function fetches
  each link (the Daytona sandbox never goes to the open web) or signs the PDF's download, and the agent server indexes
  them in the background (`indexing.py`, `links.py`).
- **Chats.** Answers carry citation chips (the section, plus the page for a PDF) and end with up to 3 follow-up chips.
- **Quiz mode.** While a quiz question is open, **I don't know**, **Hint** and **End quiz** replace the chips.
- **Learn (Beta).** One chapter, taught as a plain tutoring session: the instructions are the `socratic-tutor` skill
  word for word (`skills/`) plus a few lines, and the chapter's whole text (`learn_agent.py`), on gpt-6.3-astra at
  medium effort. The tutor runs the diagnostic, skill map, lessons and final assessment itself, in the conversation;
  the app keeps no grades or levels. A chapter over 120,000 characters comes as its outline and is read by searching.
- **Free-plan limits.** 100 messages a month (the free buttons don't count), 2 new projects a month, 25 MB of
  knowledge base and 25 MB of files per user, shown in Profile; a site-wide daily cap sits behind them.
- **Clean-up.** A daily job (`tutor-cleanup`) deletes free accounts idle 45 days, a week after a warning email, and
  acts on **Delete my account** in Settings.

The design is in [docs/design-doc-projects-kb.md](docs/design-doc-projects-kb.md); what shipped when is in
[docs/implementation-plan-projects-kb.md](docs/implementation-plan-projects-kb.md).

## Setup

```sh
uv sync
codex login                                                    # chat and grading run on your Codex subscription
```

The data lives in Supabase Postgres. Put `DATABASE_URL=...` (the session pooler or direct connection string, port
5432) and `OPENAI_API_KEY=...` (used for embeddings) in the main checkout's `.env`. All agents share that one
database, each in its own schema; this one's tables are in schema `tutor`, created on the first command along with
the `vector` extension if it is missing. Without `DATABASE_URL` every command but `capture-web` stops with a
one-line error. Docker Postgres is only for tests, which use their own URL (`DATABASE_URL_TEST`, default
localhost:5434) and never `DATABASE_URL`: `docker compose -f agents/tutor/docker-compose.yml up -d`. That also
starts PostgREST on localhost:3434, which the server tests use to run every turn through the REST API as well.

Other agents in this repo (`intake`, `chat_topic_clustering`) also read `DATABASE_URL` and are not yet in their own
schemas, so their resets and evals would act on the shared Supabase database too. Check before running them with
this `.env`.

In a worktree, either symlink `.env` (`ln -s <main checkout>/.env .env`; it is gitignored) and drop `--env-file`, or
pass it as below.

## Commands

Commands that embed or chat (`ingest`, `chat`) need `OPENAI_API_KEY`: write `uv run --env-file <main checkout>/.env`
instead of `uv run` unless you symlinked `.env` (see Setup).

```sh
uv run python -m agents tutor project create NAME --user EMAIL   # start an empty project for that user
uv run python -m agents tutor project list              # templates, then every user's projects, with source counts
uv run python -m agents tutor ingest (--project NAME --user EMAIL | --template SLUG) [--source NAME] PATH
                                   # PDF or capture folder; adds or replaces
uv run python -m agents tutor remove-source (--project NAME --user EMAIL | --template SLUG) SOURCE
                                   # deletes its chunks and quiz history
uv run python -m agents tutor capture-web URL --source NAME [--prefix PATH] [--exclude SEG ...] [--single]
                                   [--max-pages N] [--replace]   # save web pages as Markdown (below)
uv run python -m agents tutor chat --user EMAIL [--project NAME]     # ask questions, or "quiz me on chapter 3"
uv run python -m agents tutor progress --user EMAIL [--project NAME] # mastery per source and section, weakest first
uv run python -m agents tutor migrate                   # web app view, grants and row security (below)
uv run python -m agents tutor serve [--host H] [--port N] # the agent over HTTP for the web app (below)
```

Project names can repeat (each user has their own), so `--project` always means that `--user`'s project; it can be
left off `chat` and `progress` when the user has only one. `--source` defaults to the PDF's
file name or the folder's name. Re-ingesting a source replaces only that source's text and keeps its quiz history.
`exit`, `quit` or Ctrl-D ends a chat session. `--user` names a Supabase Auth account (created in the dashboard):
quiz history is per user. `TUTOR_CHAT_MODEL` overrides the chat model (default `openai-codex:gpt-6.1-terra`).

### Starter templates

A template is a project with no owner and a slug: `agentic-system-design` (Hello Interview's lessons, one source per
lesson) and `ai-engineering` (the book). No user sees a template. On a user's first app load the web app calls
`ensure_starter_projects()`, which copies *Agentic System Design* for them (sources and passages copied in SQL, no
re-embedding); *AI Engineering* went only to users who existed at the step 2 migration. Build or refresh a template
with `ingest --template SLUG` (it creates the template if missing). Users keep their copies: a later change to a
template reaches only users seeded after it.

The AI Engineering book, under the source name the evals expect:

```sh
uv run python -m agents tutor ingest --template ai-engineering --source "AI Engineering" ai-engineering.pdf
```

`tutor migrate` turned the two shared projects of before into these templates once (splitting Hello Interview into
11 lesson sources with `collection` and `sort_order` in each source's `meta`) and gave every existing user their own
copies, with their chats and quiz history moved in; it does nothing on later runs. `ingest` doesn't set a lesson's
`meta`, so re-ingest a lesson into the template with `--source "<lesson title>"` to keep its row.

### Capturing web pages

`capture-web` opens a real Chromium window with its own saved profile, follows links under a URL prefix one page at a
time (about a second apart, at most `--max-pages`, default 50), and saves each page's lesson text as Markdown in
`agents/tutor/data/web/<source-slug>/`. It doesn't ingest; look at the files, then run `ingest` on the folder.
Page text never goes to a model while capturing.

The Agentic System Design track on Hello Interview:

```sh
uv run python -m agents tutor capture-web https://www.hellointerview.com/learn/agentic-system-design/in-a-hurry/introduction \
  --prefix /learn/agentic-system-design/ --exclude vote --source "Hello Interview"
uv run python -m agents tutor ingest --project "Agentic system design" --user EMAIL \
  agents/tutor/data/web/hello-interview --source "Hello Interview"   # one source for the folder, in your own project
```

On the first run, when the start page sends the window to the site's sign-in page, sign in yourself in that window,
then press Enter in the terminal. The login is kept in the profile, so later runs skip this until the session expires. The code never
sees your password.

- `--prefix` is the URL path to stay under (default: the start URL's folder). `--exclude` skips URLs with any of
  those path segments. `--single` saves only the start page, for one blog post.
- Without `--replace`, a capture adds new pages and overwrites the ones it fetched again, but keeps files for pages
  that have since disappeared from the site; `ingest` reads the whole folder, so those stay in the source. Use
  `--replace` for a clean refresh: it empties the folder before capturing.
- The folder is named from `--source` (lowercase, runs of other characters become `-`), so two names that slugify
  the same ("Hello Interview" and "hello-interview") share one folder.

What gets saved: the page's lesson body (Hello Interview's `#markdown` element; otherwise `main`, `article` or the
whole page), without navigation, buttons, the in-lesson quiz widget (`[id^="quiz-"]`), or anything outside the
lesson such as the promo banner, "Mark as read", the comment section and the footer. Look at the first saved file
before ingesting: a page from another site may need its own content element.

Captured pages, the browser profile (`data/browser-profile/`, which holds your login) and eval cases all stay in the
gitignored `agents/tutor/data/`.

## Web app

Live at https://www.lifeopsapp.com.

| Landing page | Chats: a cited answer with follow-up chips |
|---|---|
| ![Landing page](docs/landing.png) | ![A chat answer with citation chips and follow-up chips](docs/chat.png) |
| **Quiz mode** | **Learn (Beta): a session with its skill map** |
| ![An open quiz question with I don't know, Hint and End quiz](docs/quiz.png) | ![A Learn session on LLM Fundamentals with its skill map](docs/learn.png) |
| **Knowledge Base, with the docked chat** | **Profile: usage against the free-plan limits** |
| ![The Knowledge Base with starter lessons and a docked chat](docs/kb.png) | ![Profile with messages, new projects, knowledge base and file storage left](docs/profile.png) |
| **On a phone** | |
| <img src="docs/phone.png" alt="The chat on a 390px phone screen" width="240"> | |

A React app (`web/tutor`) signs in with Supabase Auth and reads chats through PostgREST; each message goes through
the `tutor-turn` Edge Function (which wakes the Daytona sandbox via `tutor-wake` when it sleeps) to this agent's HTTP
server. Every query a chat runs is a plain Postgres function in schema `tutor` (`functions.sql`); what is done with
the rows (fusing search's two rankings, averaging mastery scores) is Python's, in `store.py`. The CLI calls them over
its direct connection; the deployed server calls them through Supabase's REST API (`/rest/v1/rpc/<function>`) as
role `tutor_agent`, because the sandbox's network policy lets it reach only Supabase's API, OpenAI and tiktoken's
download host (`deploy/daytona.py`), so it has no route to Postgres. `tutor_agent` may execute those functions and nothing else: no table grants, and
the browser's roles (`anon`, `authenticated`) may not execute them. A turn claims its chat for at most 150 s; a
second message to a busy chat gets "this chat is still answering" at once, before any model call, and isn't counted.
The Edge Functions do only what the sandbox can't: check the user's JWT, wake the sandbox, and forward the browser's
body with `user_id` set from the JWT; the server validates the body (400) and every other error is its own.
The server gives the model 100 s per turn; with its data calls (a 10 s timeout per connect, read or write) it answers within the Edge
Function's ~150 s wall clock, so the browser gets the tutor's own error rather than the platform's.
The background indexing job's calls get 60 s instead, and their Postgres functions a 50 s `statement_timeout` (Supabase's
API role allows 8 s): on the free instance the database can stall for over 10 s when a burst of links follows an idle
spell. Changing either needs both `tutor migrate` and a new sandbox.

The turn API: `POST /turn {user_id, chat_id, text?, via?, button?}` with exactly one of `text` and `button` (`idk`,
`hint`, `end_quiz`; the server writes the message, e.g. "Give me a hint."); `via` is `typed`, `starter`, `chip` or
`button`, logged for metrics. It returns `{reply, chat_id, mode, suggestions, quiz_section}`: `mode` is `answer`,
`quiz_question` or `quiz_grade`, decided from the quiz tools that succeeded (`start_quiz`, `record_grade`), never the
reply's text. The model ends replies with a `<suggestions>` block of up to 3 follow-ups; the server cuts it from the
reply and the saved history, validates it (≤ 80 chars each, else dropped) and drops it while a question is open.
The chat's `turn_state` (mode, suggestions, quiz section, hint used) is saved with the history. The buttons work only
while a question is open (else 409), Hint once per question; `end_quiz` makes no model call and isn't counted.

Pages (`web/tutor/src/lib/route.ts`):

| Path | Page |
|---|---|
| `/` | Landing page, with Log in and Join the waitlist at the top right |
| `/login`, `/signup`, `/forgot-password` | Log in, join the waitlist, reset a password |
| `/app`, `/app/chats`, `/app/chats/:chatId` | Chats (the default page): the chat, and the list of chats in a collapsible panel on the right |
| `/app/learn`, `/app/learn/:chatId` | Learn: chapter list and a Learn session |
| `/app/kb` | Knowledge Base, with a docked chat |
| `/app/plan`, `/app/settings`, `/app/profile` | Plan (coming soon), Settings (Delete my account), Profile (usage) |

Every signed-in page shares one shell: a sidebar with the project switcher and the pages above (a drawer on phones).
A signed-in visitor on any page outside `/app` is sent to `/app`; a signed-out one under `/app` goes to `/login`; an unknown
path goes to `/`. A password-reset link shows "Choose a new password" first, whatever the path. To look at the
signed-out pages without a Supabase project, start the dev server with any placeholder values, e.g.
`VITE_SUPABASE_URL=http://127.0.0.1:59999 VITE_SUPABASE_ANON_KEY=x npm run dev`.

In a chat, citations show as short highlighter chips (the section, plus the page for a PDF; the full path on hover and
for screen readers), and a quiz reply that opens with a bold score (`**1/2 — Partial.**` or `**Score: 0/2.**`) gets a
Got it / Partial / Missed badge (`web/tutor/src/lib/answer.ts`). While a reply is pending the box stays usable;
after 20 s the status says some answers take up to a minute, and a sleeping tutor says it's waking. On phones the sidebar
is a drawer behind the button at the top left, and on Chats a button at the top right opens the list of chats as a drawer.

Tests: `npm test` runs the unit tests (Vitest); `npm run test:e2e` runs the Playwright tests in `web/tutor/e2e/`,
which drive the real app in Chromium against a fake Supabase (`e2e/fake-supabase.ts`), so they need no account and
cost nothing (first run: `npx playwright install chromium`). The screenshots above, and the landing page's tour
(`public/tour/`, converted with `cwebp`), come from the same fake: `SHOTS_DIR=<folder> npx playwright test
e2e/screenshots.spec.ts` (skipped without `SHOTS_DIR`).

1. Once, and after upgrades: `uv run --env-file <main checkout>/.env python -m agents tutor migrate` (prints
   `tutor schema migrated`). It adds the transcript view, row security, the browser's grants, the agent's functions
   and role `tutor_agent` (granted to Supabase's `authenticator`); other commands never take those table locks. The
   browser sees only its user's own projects and chats, and may call one function, `ensure_starter_projects()`. The
   CLI's `chat` needs those functions too, so run it once on a new database. It waits at most 5 s for locks, so
   retry if a turn was running.
2. In Supabase → API settings, add `tutor` to the exposed schemas. **Do not run the `GRANT ALL ... TO anon,
   authenticated` snippet Supabase suggests**: it would let a user rewrite their chat's history. `tutor migrate`
   sets the right grants.
3. The agent server (in the sandbox, env `OPENAI_API_KEY`, `TUTOR_SECRET`, `TUTOR_CHAT_MODEL`, `SUPABASE_URL`,
   `SUPABASE_ANON_KEY`, `TUTOR_AGENT_TOKEN`, optional `TUTOR_DAILY_LIMIT`):
   `TUTOR_SECRET=… TUTOR_CHAT_MODEL=… uv run python -m agents tutor serve` (port 8000). Without `TUTOR_AGENT_TOKEN`
   it connects to `DATABASE_URL` directly, which is how it runs locally.
   Each user's typed, starter and chip turns first take one of their 100 monthly messages (429 at the limit; the
   free buttons `idk`, `hint`, `end_quiz` and `start_over` don't). Behind that, one daily cap is shared by the whole
   site: `TUTOR_DAILY_LIMIT` turns per UTC day (default 1000), then every account gets a 429 until midnight UTC. It counts today's `turn` rows in `activity_log` (one per turn, with its
   outcome, via, mode, latency and tokens): a turn counts once the model is called, even if it then fails, since the
   model bills it; one refused earlier (unknown or busy chat, a closed quiz, the cap itself) or an `end_quiz` doesn't.
   The CLI and evals are not limited.
4. Edge Functions, env `DAYTONA_API_KEY`, `DAYTONA_SANDBOX_ID`, `TUTOR_SECRET` (the same value), `ALLOWED_ORIGIN`
   (the web app's origin), and locally `AGENT_URL` (e.g. `http://host.docker.internal:8000`, skips Daytona):
   `supabase functions serve --env-file <file>`.
5. The browser app: `cd web/tutor && npm install && npm run dev`, with `.env.local` holding `VITE_SUPABASE_URL` and
   `VITE_SUPABASE_ANON_KEY` (see `.env.example`).

Accounts are by invitation. `/signup` is a waitlist: a visitor leaves an email (`join_waitlist`, the one function a
signed-out visitor may call; the browser can't read the list). To let people in:

1. `python -m agents tutor waitlist` lists who is waiting, longest wait first.
2. Supabase → Authentication → Users → **Invite user** emails them a link, which opens the app on "Choose a password".
   If the link has expired, **Forgot your password?** on the log-in page sends them a new one.
3. They leave the list when they first open the app; until then they show as `(invited)`.

The waitlist only holds if Supabase refuses public sign-ups: Authentication → Sign In / Providers → turn off **Allow new
users to sign up**. Otherwise anyone can still create an account through the Auth API. Invites work with it off.

Users can reset a forgotten password. The app asks Supabase to send those links back to its own origin, so every origin it runs on must be an
allowed redirect URL (see Deploy, step 4). Supabase's built-in email sender only sends a few emails an hour; connect
your own SMTP provider for real use.

### Deploy

After the code is merged to `main` (the sandbox clones it from GitHub). Keep the server's deploy-only values
(`TUTOR_SECRET`, `TUTOR_CHAT_MODEL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `TUTOR_AGENT_TOKEN`, optionally
`TUTOR_DAILY_LIMIT`) in their own env file rather than the main
`.env`, so the CLI keeps chatting on Codex. Make the secret with `openssl rand -hex 32`. Mint the token with
`SUPABASE_JWT_SECRET=… uv run python -m agents tutor agent-token` (Supabase → Settings → JWT Keys → the legacy JWT
secret), e.g. `printf 'TUTOR_AGENT_TOKEN=%s\n' "$(... agent-token)" >> prod.env` (it prints the bare token) so it never lands in your scrollback: an HS256 JWT for role
`tutor_agent`, valid 10 years. It stops working when the legacy JWT secret is revoked or rotated (moving to the new
signing keys alone doesn't revoke it); re-run the data-path check below after any JWT or API-key change. If the
token leaks, `REVOKE tutor_agent FROM authenticator;` in the SQL editor disables it at once; then rotate the legacy
secret, re-grant (`tutor migrate`), mint a new token and recreate the sandbox. Run `tutor migrate` before deploying,
so the functions and the role exist.

**When a release changes the functions' names or arguments** (as the move to `search_candidates` and short argument
names did), `tutor migrate` replaces them at once, so the running sandbox's calls fail: every turn gets 502 "the
tutor can't reach its database" until the new sandbox from step 1 is up and `DAYTONA_SANDBOX_ID` (step 4) points at
it. Run `migrate`, `create` and the secret update back to back; the image build takes a few minutes of that window.
A CLI on an older checkout breaks the same way.

1. **Agent server on Daytona.**
   `uv run --group deploy --env-file <main checkout>/.env --env-file <prod.env> python -m agents.tutor.deploy.daytona create`
   (Daytona v2, https://app.daytona.com. The main `.env` gives `DAYTONA_API_KEY`, which needs read, write and delete on
   sandboxes and `write:images`, and `OPENAI_API_KEY`; the sandbox gets no `DATABASE_URL`, it couldn't
   reach Postgres anyway). `create` refuses to run without `SUPABASE_URL`, `SUPABASE_ANON_KEY` and
   `TUTOR_AGENT_TOKEN`. `TUTOR_CHAT_MODEL` must be an
   `openai:` model such as `openai:gpt-6.1-terra`: the sandbox has no Codex login, so `create` refuses
   `openai-codex:`, and the deployed chat is billed to `OPENAI_API_KEY` (see Cost). It builds an image with the repo
   at `main`'s current commit (`--branch` picks another), starts a private sandbox in Daytona's `us-east` region that stops
   after 15 idle minutes (or 24 hours after a start, even if busy), waits for `/health` and prints `DAYTONA_SANDBOX_ID=…`. The first build takes a few minutes.
   The server is the image's entrypoint, so it comes back on every start: a stopped sandbox answered `/health` about
   3 s after a wake (measured on v2, 2026-12-31). `status|start|stop|delete [ID]` manage it. New code needs a new `create`;
   then update the `DAYTONA_SANDBOX_ID` secret below and `delete` the old sandbox. Its image stays in Daytona and is
   billed as storage until you delete it in the dashboard.
2. **Edge Functions.** Put `DAYTONA_API_KEY`, `DAYTONA_SANDBOX_ID`, `TUTOR_SECRET` (the server's value) and
   `ALLOWED_ORIGIN` (the web app's address, `https://www.lifeopsapp.com`, no trailing slash; only one is accepted) in a file, then
   `supabase secrets set --project-ref <ref> --env-file <file>` and
   `supabase functions deploy tutor-turn tutor-wake tutor-index otel-relay --project-ref <ref>`. Passing a file keeps the values out of your
   shell history. `otel-relay` carries traces to Logfire and takes its own secret (see Tracing). Supabase provides `SUPABASE_URL` and `SUPABASE_ANON_KEY` to functions itself.
3. **Web app on AWS Amplify Hosting.** Create an app from GitHub `YichiZ/agent-pydantic`, branch `main`, tick "My app
   is a monorepo" with root `web/tutor`; the build spec is `amplify.yml` at the repo root (it pins Node 22, which Vite
   needs). Under Advanced settings add `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY`; Amplify adds
   `AMPLIFY_MONOREPO_APP_ROOT` itself. These are read at build time, so redeploy after changing them. Under Rewrites
   and redirects add the single-page-app rule: source
   `</^[^.]+$|\.(?!(css|gif|ico|jpg|js|png|txt|svg|woff|woff2|ttf|map|json|webp)$)([^.]+$)/>`, target `/index.html`,
   type `200 (Rewrite)`. Without it, opening `/login`, `/signup` or `/app` directly (or from an email link) is a 404.
   The live app is https://www.lifeopsapp.com (app id `d1bdtuu1pmh5v9`, region `us-east-1`).
   Every push to `main` builds and deploys. To check a deploy (after `aws login`):
   `aws amplify list-jobs --region us-east-1 --app-id <app id> --branch-name main --max-items 3` shows each job's
   commit and status; `aws amplify list-apps --region us-east-1` finds the app id.
4. **Supabase Auth.** In Authentication → URL Configuration, set the Site URL to the web app's address and add the redirect
   URLs `https://www.lifeopsapp.com/**` and `http://localhost:5173/**` (local dev). Without them,
   confirmation and reset emails fall back to the default `http://localhost:3000`.

5. **Clean-up job (`tutor-cleanup`, step 7).** Daily: warns free accounts idle 38+ days, deletes those warned 7+
   days ago and idle since, acts on **Delete my account**, fails uploads stuck in pending for 30+ minutes and removes
   orphan files in `kb-files`, and alerts at 80% of Supabase Free (database or Storage). `never_delete` and premium
   accounts are never warned or deleted (a premium account's own deletion request is honoured). The rules are in
   `supabase/functions/_shared/cleanup.ts`; the queries are `cleanup_accounts`, `cleanup_files`, `fail_stuck_sources`
   and `capacity_usage` (service_role only). In order:
   1. `tutor migrate` (adds the functions and `delete_my_account`).
   2. `never_delete` on test@example.com and the owner's account (confirm which), in the SQL editor:
      `UPDATE auth.users SET raw_app_meta_data = raw_app_meta_data || '{"never_delete": true}' WHERE email IN ('test@example.com', '<owner>');`
      (or the Admin API's `updateUserById(id, {app_metadata: {never_delete: true}})`). User state lives in
      `app_metadata`: `plan`, `never_delete`, `warned_at`, `warn_failed_days`, `warn_undeliverable`; users can't edit it.
   3. Secrets, from a file as above: `CLEANUP_SECRET` (`openssl rand -hex 32`), `OWNER_EMAIL` (alerts), and for
      sending, once the Resend domain is verified (SPF, DKIM, DMARC): `RESEND_API_KEY`, `CLEANUP_FROM`
      (`Tutor <support@lifeopsapp.com>`) and `CLEANUP_SENDING=on`. `APP_URL` overrides the link in the email (default
      the web app's address). Without `CLEANUP_SENDING=on` and both Resend values, a live run sends nothing and deletes
      no inactive account; it lists who it would warn and delete, and still acts on deletion requests and files.
   4. `supabase functions deploy tutor-cleanup --project-ref <ref>` (`verify_jwt = false` in `supabase/config.toml`:
      the function checks the `x-cleanup-secret` header itself). Supabase provides `SUPABASE_SERVICE_ROLE_KEY`.
   5. Rehearse: on a fresh production copy, or against production as a dry run (the default; it changes nothing):
      `curl -s -X POST https://<ref>.supabase.co/functions/v1/tutor-cleanup -H "x-cleanup-secret: $CLEANUP_SECRET" -d '{}'`.
      The JSON report lists `would_warn`, `would_delete` (with each account's passages and file bytes), stuck
      sources, orphan files and `alerts`. Check that no `never_delete` or premium account is listed and every file
      path starts with its own user's id.
   6. Schedule it with `pg_cron` and `pg_net` (Database → Extensions), keeping the secret in Vault:
      ```sql
      SELECT vault.create_secret('<CLEANUP_SECRET>', 'tutor_cleanup_secret');
      SELECT cron.schedule('tutor-cleanup', '0 3 * * *', $$
        SELECT net.http_post(
          url := 'https://<ref>.supabase.co/functions/v1/tutor-cleanup',
          headers := jsonb_build_object('content-type', 'application/json', 'x-cleanup-secret',
            (SELECT decrypted_secret FROM vault.decrypted_secrets WHERE name = 'tutor_cleanup_secret')),
          body := '{"mode": "live"}', timeout_milliseconds := 120000)
      $$);
      ```
      Each run's report is in the function's logs (Edge Functions → tutor-cleanup → Logs); lines starting
      `ALERT` need the owner, and are also emailed to `OWNER_EMAIL` when sending is on.
   7. **First live warning run, and any run the brake stops** (more than 20 accounts and more than 20% of free
      accounts due at once): the scheduled run alerts and does nothing for that group. Approve once by hand:
      `curl … -d '{"mode": "live", "approve_bulk": true}'`. A run sends at most 50 emails and deletes at most 50
      accounts (Resend's free plan allows 100 emails a day); the rest go on the next days.
6. **Auth emails through Resend (custom SMTP).** Supabase's built-in sender has a low hourly limit that would block
   sign-ups. Authentication → Emails → SMTP Settings: enable custom SMTP, host `smtp.resend.com`, port `465`, user
   `resend`, password a Resend API key (a separate sending-only key is best), sender `support@lifeopsapp.com`, name
   `Tutor`. Then raise Authentication → Rate Limits → emails per hour to what you expect. Send yourself a password
   reset to check it.

**Checking a deploy.**

- CORS: a preflight must echo only the web app's address.
  `curl -si -X OPTIONS https://<ref>.supabase.co/functions/v1/tutor-turn -H 'Origin: https://www.lifeopsapp.com' -H 'Access-Control-Request-Method: POST'`
  shows `access-control-allow-origin: https://www.lifeopsapp.com`; any other `Origin` gets the same value
  back, so other sites' browsers refuse the reply.
- Sleep and wake: run the deploy script's `stop`, then send a message on the site. While stopped, Daytona's proxy answers
  `409 SANDBOX_NOT_RUNNING`; `tutor-turn` reports that as asleep, the browser calls `tutor-wake` and resends once.
- The browser's roles can't call the agent's functions: `curl -si -X POST https://<ref>.supabase.co/rest/v1/rpc/finish_turn -H "apikey: $SUPABASE_ANON_KEY" -H 'Content-Profile: tutor' -H 'content-type: application/json' -d '{"turn":0,"result":"ok","turn_meta":{}}'`
  gives `401` (permission denied); a signed-in user's token gets `403`.
- The sandbox reaches its data (not just `/health`): get the preview URL and token with
  `curl -s -X POST -H "Authorization: Bearer $DAYTONA_API_KEY" https://api.daytona.com/sandboxes/$DAYTONA_SANDBOX_ID/ports/8000/preview-url`,
  then post a turn for a chat that doesn't exist:
  `curl -si -X POST <url>/turn -H "x-daytona-preview-token: <token>" -H "x-tutor-secret: $TUTOR_SECRET" -H 'content-type: application/json' -d '{"user_id":"00000000-0000-0000-0000-000000000000","chat_id":"00000000-0000-0000-0000-000000000000","text":"hi"}'`.
  `404 no such chat` means the server looked the chat up through the REST API, with no model call and nothing
  counted; `502 the tutor can't reach its database` means `SUPABASE_URL`, the anon key or the token
  is wrong (or `tutor migrate` hasn't run).
- The site: open the web app, sign in, ask a question, and check the reply cites its source.

### Tracing

The server sends every turn's spans (model requests, tool calls and results) to Logfire. The Daytona sandbox can't
reach Logfire (its network policy allows only a few hosts), so in the sandbox spans go sandbox → the `otel-relay` Edge
Function → Logfire: `trace_to_logfire()` in `server.py` exports OTLP/HTTP to `$LOGFIRE_RELAY_URL/v1/traces` with
`Authorization: $LOGFIRE_TOKEN`. The relay (`supabase/functions/_shared/otel_relay.ts`) is generic: it holds no token,
forwards `/v1/traces|logs|metrics` with the caller's own Logfire write token, picks the region from the token
(`pylf_v…_us_` or `_eu_`), and refuses (401) any token whose SHA-256 isn't in its `OTEL_RELAY_ALLOWED_SHA256`
secret, so other sandboxes and Logfire projects can use it too.

- Sandbox env (forwarded by `deploy/daytona.py create` when set): `LOGFIRE_TOKEN` (a Logfire write token) and
  `LOGFIRE_RELAY_URL=https://<ref>.supabase.co/functions/v1/otel-relay`. With neither set nothing is traced; locally,
  `LOGFIRE_TOKEN` alone (or `.logfire/`) sends straight to Logfire.
- Allow a project: `printf %s "$TOKEN" | shasum -a 256`, append the hash to `OTEL_RELAY_ALLOWED_SHA256`
  (comma-separated) with `supabase secrets set --project-ref jnnovzgmezuagvaphxqf OTEL_RELAY_ALLOWED_SHA256=<hashes>`,
  then `supabase functions deploy otel-relay --project-ref jnnovzgmezuagvaphxqf` (`verify_jwt = false` in
  `supabase/config.toml`: callers send a Logfire token, not a Supabase JWT).

## What you can ask

Talk to it in plain English; it decides when to search the project's sources and when to quiz you. A chat is in one
project and sees all of that project's sources, never another project's. Run `progress` to see the source, chapter
and section names it knows (for a web source, each page is one lesson).

**Questions about your sources, and beyond them.** What comes from a source has a citation naming it, so you can go
back and read it: `[Source › section path, p. N]` for a PDF, `[Source › page › heading](url)` for a web page. When an
answer draws on several sources it says which claim came from which, and points out where they disagree. It also uses
what it knows (examples, opinions, topics the sources leave out) and makes plain when it goes beyond them.

- Concepts: "What is RAG?", "Explain how sampling temperature works."
- Comparisons: "When should I finetune instead of using RAG?", "How do the evaluation approaches differ?"
- Reasons: "Why would you try prompt engineering before finetuning?"
- Within one source, chapter or lesson: "What does the Hello Interview RAG lesson say about chunking?", "In chapter
  3, what metrics are discussed?" (chapter numbers or names both work)
- How to study: "How should I learn this?", "I have an interview on Friday and an hour a day. What should I read?"
- Follow-ups: "Give me an example of that.", "Which page was that on?"

**Quizzes.** One question at a time, testing understanding (explain, why, compare, when), not trivia.

- "Quiz me": picks from all the project's sources, favouring sections you haven't seen or keep missing.
- "Quiz me on Hello Interview", "Quiz me on chapter 4" or "Quiz me on evaluation": limits it to a source or a
  collection of them (Hello Interview's lessons), a chapter or lesson, or a topic.
- Answer in your own words. It grades 0 (missed), 1 (partial) or 2 (got it), says what you got right and what you
  missed with a citation, and saves the grade.
- Mid-quiz you can ask a follow-up ("why is that?") and then say `next` for another question.

**Your progress.** `progress` lists each source in turn: a PDF's chapters in book order with their sections weakest
first, a web source's lessons weakest first. Each shows `unseen` or the mean of your last three grades (0.0–2.0).
Re-ingesting or re-capturing a source keeps this history (a web lesson is keyed by its URL, so a renamed page keeps
its grades); `remove-source` deletes it.

The bot can't see figures or images, and only knows table contents that the PDF's text layer has. Ask it about
something outside the project's sources and it will say they don't cover it.

A PDF needs bookmarks (an outline): chapters and sections come from them. A captured page's headings play the same
part.

## Cost

- Embedding the whole book (`ingest`): about $0.005 with `text-embedding-3-small`. A captured web source costs in
  proportion to its text.
- Capturing web pages: nothing (local browser, no model).
- Each question you ask (one query embedding): about $0.0000004.
- Chat and grading, locally: on your Codex subscription, no API charge.
- Chat and grading in the deployed sandbox: on `OPENAI_API_KEY` (`openai:gpt-6.1-terra`, about $1 per million input
  and $5 per million output tokens). A turn is usually a few thousand input tokens, so well under a cent.
  The server caps the whole site at `TUTOR_DAILY_LIMIT` turns per UTC day (default 1000), counting every turn that
  reached the model, which bounds the deployed chat at roughly $5 a day.
- Daytona: a sandbox costs compute only while it runs (it stops after 15 idle minutes) and storage for its disk
  while stopped and for its image.

## Evals

```sh
uv run python -m agents.tutor.evals [--kind retrieval|answer|all] [--project NAME]   # default all, "AI engineering"
# every run needs --user EMAIL (or env TUTOR_EVAL_USER): it uses that user's project of that name, and attempts it
# makes are deleted again
uv run python -m agents.tutor.evals --kind judged --cases evals-agentic-judged.json [--calibrate]
uv run python -m agents.tutor.evals --kind judged --cases evals-ai-engineering-judged.json [--calibrate]   # the book
```

Evals need `agents/tutor/data/evals-ai-engineering-retrieval.json` (gitignored: the cases are tailored to the book);
without it they stop with a one-line error. Each run prints a summary and the failing case ids, and writes per-case
detail to `agents/tutor/data/eval-runs/<timestamp>.json`.

- **Retrieval** (20 cases): does `db.search` (hybrid, k=6) return a chunk from the expected section? Reports hit@1,
  hit@6 and MRR@6, overall and per style: `term` (names the book's term; tests the keyword leg), `paraphrase` (avoids
  the book's terms; tests the vector leg), `scoped` (searched within one chapter), `cross` (answer spans two
  sections). Time is embed + SQL per query; cost is query embedding tokens at $0.02/1M.
- **Answer** (6 cases): one fresh `study_agent()` conversation per case on the real models. `cite`: the answer cites
  the expected section (`[Source › path, p. N]` or `[Source › path](url)`; the source name is dropped before
  matching). `not_covered`: says, in any wording, that the source doesn't have it. `quiz`: "quiz me
  on chapter 6" makes `start_quiz` find a section, ends with a question and writes no attempt (any attempts a run
  creates are deleted). Chat runs on the Codex subscription ($0; tokens reported); cost is query embeddings.

Baseline (measured on local Docker Postgres; Supabase adds network round trips, so record a new row there before
comparing times):

| Date | Kind | n | Accuracy | Mean / p95 time | Cost | Fails |
|------|------|---|----------|-----------------|------|-------|
| 2026-12-15 | retrieval, all | 20 | hit@1 0.70, hit@6 0.95, MRR 0.80 | 0.25 s / 0.31 s | $0.000006 (303 tokens) | r06 (paraphrase) |
| | retrieval, term | 7 | hit@1 1.00, hit@6 1.00, MRR 1.00 | 0.28 s / 0.49 s | | |
| | retrieval, paraphrase | 8 | hit@1 0.38, hit@6 0.88, MRR 0.58 | 0.24 s / 0.29 s | | |
| | retrieval, scoped | 3 | hit@1 0.67, hit@6 1.00, MRR 0.75 | 0.23 s / 0.26 s | | |
| | retrieval, cross | 2 | hit@1 1.00, hit@6 1.00, MRR 1.00 | 0.23 s / 0.24 s | | |
| 2026-12-15 | answer, all | 6 | 5/6 | 6.9 s / 10.7 s | $0.000001 embeddings; chat 25.8k in / 1.5k out tokens, Codex $0 | a06 (quiz) |
| | answer, cite | 3 | 3/3 | 8.0 s / 10.7 s | | |
| | answer, not_covered | 2 | 2/2 | 7.3 s / 8.3 s | | |
| | answer, quiz | 1 | 0/1 | 2.9 s / 2.9 s | | |
| 2026-12-18 | retrieval, all (Supabase) | 20 | hit@1 0.70, hit@6 0.95, MRR 0.79 | 0.37 s / 0.59 s | $0.000006 (303 tokens) | r06 (paraphrase) |
| | retrieval, term | 7 | hit@1 1.00, hit@6 1.00, MRR 1.00 | 0.47 s / 1.06 s | | |
| | retrieval, paraphrase | 8 | hit@1 0.38, hit@6 0.88, MRR 0.57 | 0.33 s / 0.59 s | | |
| | retrieval, scoped | 3 | hit@1 0.67, hit@6 1.00, MRR 0.75 | 0.27 s / 0.29 s | | |
| | retrieval, cross | 2 | hit@1 1.00, hit@6 1.00, MRR 1.00 | 0.34 s / 0.35 s | | |
| 2026-12-19 | answer, all (Supabase, after chips and quiz mode) | 6 | 5/6 | 6.9 s / 8.5 s | $0.000001 embeddings; chat 34.2k in / 1.6k out tokens, Codex $0 | a06 (quiz) |


a06 fails because the model passes the scope as "chapter 6", which `start_quiz` matches to no section.

### Judged eval (Agentic system design)

`--kind judged` runs the cases in `--cases` (here `agents/tutor/data/evals-agentic-judged.json`, gitignored: the
questions and reference answers paraphrase the paid course). 35 cases: 5 candidate questions were written per lesson for
all 11 lessons, the top 3 per lesson kept (33), plus 2 the course doesn't cover. Each asks for something a model could
only know from the lesson. Styles: `fact` (a number or design choice specific to the course), `deep` (late section,
table or list), `paraphrase` (none of the passage's key words), `disambiguate` (the topic is on several pages; asks for
this page's take), `cross` (two places), `not_covered`.

Per case: retrieval ranks of the expected sections (hit@6, MRR), one fresh tutor answer, citation hit (a citation
points into an expected section), and a verdict from a judge agent (`judge.py`, same Codex model, $0) that sees the
question, the reference answer, its key facts and the tutor's answer, but not the page: `correct` (1), `partial`
(0.5, a key fact missing), `wrong` (0, contradicts the reference, or for `not_covered` invents a specific). Run
`--calibrate` first: it grades each reference answer (should be `correct`) and another case's answer (should be
`wrong`) without running the tutor, so a judge that can't tell them apart is caught before its scores are trusted.

Results (Supabase, Codex `gpt-6.1-terra` for tutor and judge). Calibration 2026-12-18: references → correct 35/35,
swapped answers → wrong 34/35 (b08's swap was half on-topic; the judge said partial).

| Date | Style | n | Score (c/p/w) | Cite | Retrieval hit@6 / MRR | Tutor mean / p95 | Judge mean / p95 | Cost | Wrong or partial |
|------|-------|---|---------------|------|-----------------------|------------------|------------------|------|------------------|
| 2026-12-18 | all | 35 | 0.89 (28/6/1) | 30/33 | 0.90 / 0.72 | 7.2 s / 11.4 s | 2.5 s / 3.4 s | $0.00003 embeddings; tutor 139k in / 9.8k out, judge 23k / 2.1k tokens, Codex $0 | b08, b04, a15, c01, a06, d01, c11 |
| | cross | 3 | 0.67 (2/0/1) | 3/3 | 0.67 / 0.53 | 10.9 s / 15.7 s | 2.7 s / 3.5 s | | a15 (wrong) |
| | deep | 11 | 0.95 (10/1/0) | 10/11 | 1.00 / 0.79 | 6.6 s / 9.2 s | 2.4 s / 3.3 s | | c11 |
| | disambiguate | 7 | 0.93 (6/1/0) | 7/7 | 1.00 / 0.90 | 6.3 s / 9.2 s | 2.4 s / 3.0 s | | a06 |
| | fact | 5 | 0.90 (4/1/0) | 5/5 | 1.00 / 0.76 | 5.8 s / 7.4 s | 2.3 s / 2.8 s | | c01 |
| | not_covered | 2 | 1.00 (2/0/0) | n/a | n/a | 8.0 s / 9.2 s | 2.5 s / 2.6 s | | |
| | paraphrase | 7 | 0.79 (4/3/0) | 5/7 | 0.71 / 0.60 | 8.3 s / 11.4 s | 2.5 s / 3.4 s | | b08, b04, d01 |
| 2026-12-19 (after chips and quiz mode) | all | 35 | 0.91 (29/6/0) | 31/33 | 0.90 / 0.72 | 7.0 s / 10.4 s | 2.1 s / 2.8 s | $0.00003 embeddings; tutor 146k in / 11.7k out, judge 24k / 2.1k tokens, Codex $0 | b08, c01, a06, a08, a03, d01 |
| | cross | 3 | 1.00 (3/0/0) | 3/3 | 0.67 / 0.53 | 9.5 s / 14.7 s | 2.0 s / 2.0 s | | |
| | deep | 11 | 1.00 (11/0/0) | 11/11 | 1.00 / 0.79 | 6.5 s / 10.4 s | 2.0 s / 2.2 s | | |
| | disambiguate | 7 | 0.93 (6/1/0) | 7/7 | 1.00 / 0.90 | 5.9 s / 6.6 s | 2.0 s / 2.2 s | | |
| | fact | 5 | 0.90 (4/1/0) | 5/5 | 1.00 / 0.76 | 6.5 s / 7.7 s | 2.2 s / 2.8 s | | |
| | not_covered | 2 | 1.00 (2/0/0) | n/a | n/a | 6.2 s / 6.4 s | 2.1 s / 2.2 s | | |
| | paraphrase | 7 | 0.71 (3/4/0) | 5/7 | 0.71 / 0.60 | 8.6 s / 10.2 s | 2.4 s / 3.4 s | | |
| 2026-12-26 (open prompt; local Postgres, 5 runs at once beside another eval, so times aren't comparable) | all | 35 | 0.84 (25/9/1) | 28/33 | same retrieval | 21.8 s / 45.0 s | not compared | $0.00003 embeddings; tutor 152k in / 9.9k out, judge 22k / 2.4k tokens, Codex $0 | a12 (wrong), b04, a06, c11, b13, b08, c01, a05, a03, d01 |
| 2026-12-27 (conversational wording: short prose, no bold, light citations; local Postgres, 5 at once) | all | 35 | 0.84 (25/9/1) | 29/33 | same retrieval | 5.5 s / 7.1 s | not compared | embeddings only; tutor 172k in / 8.9k out, judge 21k / 2.2k tokens, Codex $0 | a12 (wrong), b04, a06, c11, a08, b08, c01, a05, a03, d01 |

The open prompt answers more freely, so it leaves out a few more of the course's own details; a12 is "wrong" because it
says the course overstates a claim, which the judge counts as contradicting the reference. It still said so in all 4
cases the sources don't cover (2 here, 2 from the book).

Misses track retrieval: the three partials whose expected section was missing or at rank 6 (b08, b04, c11) are the
three wrong citations. a15 found one of its two sections only at rank 6 and said the lesson didn't cover the second.

### Link evals (step 6)

`uv run python -m agents.tutor.link_evals --kind ssrf|extract|all` (§8.2; needs `deno`). Both kinds go through the
tutor-index Edge Function's fetch (`supabase/functions/_shared/fetch.ts`, run locally with `deno run`), which is what
fetches a link since the sandbox stopped going to the open web. **SSRF**: 24 addresses (loopback, private, metadata,
odd IPv4 notations, IPv4 inside IPv6, public names that resolve to loopback, plain http, other ports, credentials)
must be refused before anything is sent (real DNS); redirects to internal addresses are covered offline by
`fetch_test.ts`. **Extract**: public pages listed in `data/evals-links.json` (gitignored: key paragraphs are copies of
the pages, taken from their rendered visible text, not from trafilatura); a case passes when every key paragraph is
in the extracted text (at least 90% of its words) in the expected mode. No model calls. Time is the fetch's.

| Date | Eval | n | Accuracy | Mean / p95 | Cost | Failures |
|---|---|---|---|---|---|---|
| 2026-12-19 | ssrf | 23 | 23/23 blocked (server fetch and proxy) | 0.01 s / 0.04 s | $0 | |
| | extract, plain (`web`) | 4 | 4/4 (found 4, cheapest 4) | 0.15 s / 0.2 s | $0 | |
| | extract, JavaScript (`web_rendered`, Chromium via the proxy) | 3 | 3/3 (found 3, cheapest 3) | 1.6 s / 1.9 s | $0 | |
| | extract, cookie wall / "Read more" (`web_agent`) | 0 | not run: needs the crawl agent's model calls | | | |
| 2026-12-19, Edge fetch | ssrf | 24 | 24/24 blocked (`fetch.ts`, real DNS) | 0.00 s / 0.01 s | $0 | |
| | extract, plain (`web`) | 4 | 4/4 (found 4, cheapest 4) | 0.23 s / 0.32 s (all 7) | $0 | |
| | extract, JavaScript | 3 | 0/3: expected, no browser any more (§5.3) | | $0 | j1–j3 needs_login |

### Edge evals (`edge_evals/`)

429 cases that push real PDFs, real links and student habits through the real `/index` and `/turn` endpoints. Each case
carries a prediction (`p_pass`, `why`) that is logged before its first run and never rewritten, so a surprise is one we
can prove we didn't expect. `edge_evals/confirmed.txt` lists the 39 that were predicted to pass at 0.70 or more and fail
in at least half of all their valid trials: use it as the regression set for any fix.

`edge_evals/retired.txt` lists 41 Learn cases that are skipped since Learn became a plain session (#114): they press its
removed buttons, are scored from the grades and levels it no longer saves, or expect rules that changed. The other 388
run, 40 of them on Learn. None has been scored on the new Learn yet.

```sh
export DATABASE_URL=postgresql://postgres:postgres@localhost:5434/<a migrated scratch db>   # refuses any other host
uv run python -m agents.tutor.edge_evals.run --only $(cat agents/tutor/edge_evals/confirmed.txt) --trials 3
uv run python -m agents.tutor.edge_evals.run --only quiz- web- --concurrency 9   # by id prefix
```

Needs `deno` (links are fetched by the Edge Function's own code) and Playwright's Chromium (invented fixtures are printed
to PDF). `ERR` means our own overload (timeouts, rate limits, too many database connections) and counts neither way:
keep concurrency at 9 or below. Results and predictions go to `data/edge-runs/` (gitignored).

| Date | Set | Valid trials | Passed | Turn time median / mean / p95 | Chat tokens |
|------|-----|--------------|--------|-------------------------------|-------------|
| 2026-12-22 | all | 1,567 | 1,138 (73%) | 5.7 / 16.0 / 54.9 s | 18.2M in / 0.57M out, Codex $0 |
| | confirmed | 257 | 27 (11%) | 5.5 / 16.1 / 53.6 s | 2.6M in / 0.08M out, Codex $0 |

Times were measured with up to 36 conversations at once, so they are upper bounds. Embeddings use the paid OpenAI key;
their cost wasn't recorded.

### Socratic eval (Learn mode, retired 2027-01-01)

Simulated learners (Novice, Misconceptions, Expert, Bluffer; design doc §8.2) took sessions with the Learn agent and a
checker graded them. It measured the grades, levels and phases the app used to keep, so it went when Learn became a plain
session with none of them; the code is in git history (`socratic_evals.py`). The rounds below describe the older Learn.
Scores are provisional: the checker was never calibrated against hand labels.

Three eval-and-fix rounds on local Docker Postgres (2026-12-19). Sessions: 4 personas per chapter plus 1 resume case;
the Novice sessions that leaked twice are left out. "Grading" is agreement with the checker (mean / worst session).

| Round | Chapters | Sessions | Grading | Wrong graded correct | Time per turn | Cost | §8.2 targets met |
|-------|----------|----------|---------|----------------------|---------------|------|------------------|
| 1 | llm, aie5 | 9 | 0.98 / 0.95 | 0 | 4.4 s (46 session-min) | $0.00003 embeddings; Codex $0 | 8 of 18 |
| 2 | llm, aie5 | 9 (1 left out) | 0.97 / 0.86 | 0 | 4.3 s (44 session-min) | $0.00002 embeddings; Codex $0 | 8 of 18 |
| 3 | llm, aie5, rag, aie6 | 17 (3 left out) | 0.95 / 0.73 | 0 | 5.4 s (122 session-min) | $0.00008 embeddings; Codex $0 | 8 of 18 |
| 4 (2026-12-26, 10 opening questions and gaps) | llm, aie5 | 8 (1 never started, 3 cut off by model timeouts or a dropped connection) | 0.95 / 0.82 | 0 | 14.8 s, see below (130 session-min) | Codex $0 | 9 of 20 |
| 5 (2026-12-27, missed ideas settled in the final check) | llm, aie5 | 8 (1 novice left out of the scores) | 0.96 / 0.84 | 0 | 5.8 s (58 session-min for the 7 scored) | Codex $0 | 12 of 19 |
| 6 (2026-12-31, rounds of 5, one second try after a miss) | llm, aie5 | 8 (1 novice left out of the scores) | 0.93 / 0.65 | 0 | 5.0 s (47 session-min for the 7 scored) | under $0.0001 embeddings; Codex $0 | 9 of 19 |
| 7 (2026-12-31, second tries must not name what was missing) | llm, aie5 | 8 (both novices left out of the scores) | 0.96 / 0.90 | 0 | 5.0 s (37 session-min for the 6 scored) | under $0.0001 embeddings; Codex $0 | 10 of 18 |
| 8 (2026-12-31, the socratic-tutor skill and a lesson per subskill) | llm, aie5 | 8 (one novice on its second try) | 0.95 / 0.81 | 0 | 5.6 s (60 session-min) | under $0.0001 embeddings; Codex $0 | 12 of 19 |

Round 3: met 0 invented subskills, answerable, 0 wrong graded correct, misconceptions found (4/4), no loops, no
flattery, teach-back strictness, spaced review. Missed by a little: coverage (one session at 0.70), grounding (one at
0.95), one question per turn (worst 0.85), answer leaks (worst 0.91), grading (one Bluffer session at 0.73), 2
contradictions in one session, diagnostic gap (the Bluffer at 1.71). Missed by a lot: messages to mastery (Expert
22-36 against 15, because levels 4-5 need two spaced checks per subskill; no Novice session both stayed in its ledger
and finished within the 80-message cap), and false mastery (2 Bluffer sessions reached level 4 on one subskill; no
Bluffer reached mastered).

Round 4: every session that started asked exactly 10 opening questions, reached every subskill in them, and kept all
its new questions on the app's target; no false mastery and no contradictions. Gaps opened / left at the end: Novice
11/1 and 10/1, Misconceptions 4/0 and 2/0, Expert 0/0 and 1/0, Bluffer 6/2. Messages to mastery: Expert 29 (22 in
round 3), Misconceptions 57 and 47 (58 and 34); the other sessions hit the cap or were cut off. Missed by a little:
grounding (one session at 0.86), leaks (0.91), grading (the Bluffer at 0.82). An earlier run the same day is left out:
other evals ran beside it and 7 of its 8 sessions timed out.
Time per turn isn't comparable with rounds 1-3: Codex was slow that evening. Timed side by side, the old Learn's first
turn took 63-98 s and the new one's 80 s or timed out at 100 s; on a quiet connection new turns took 4-6 s (17 s for the first). Input
per turn is up from about 19k to 25k tokens on these chapters.

Round 5: 5 of 8 sessions reached mastered within 80 messages, against 1 of 8 in the run before the change (same day,
same cases, worked examples already in). Experts took 41 and 50 messages (64 and never), Misconceptions 62 and 41 (never,
never), and one Novice 80 on its second try (its first leaked too often, so the scores leave it out). Every session that
entered the final check finished without going back, after 3-6 follow-ups on the explanation. No Bluffer reached the
final check. Missed: coverage (both Bluffers at 0.70), leaks (worst 0.83), grading (one Bluffer at 0.84), diagnostic gap (1.11),
planted beliefs (one session never tested them) and messages to mastery. The checker disagreed with one pass: that
explanation and its 3 follow-ups never covered the chapter's security metrics. One run per case, so expect some noise.

Rounds 6 and 7: every session asked exactly 5 opening questions. In round 6 one Bluffer session gave answers away in 58%
of the tutor's messages (0.42 against the target's 0.95; the worst before was 0.78): second tries got easier by naming
the missing piece. Round 7 tells the tutor not to, and that case scored 0.95. Round 7 took Experts 34 and 36 messages
to mastery (41 and 50 in round 5) and Misconceptions 42 and 38 (62 and 41); no Bluffer got there. The simulated Novice
used terms it shouldn't know in both chapters, so round 7 says nothing certain about beginners; those two sessions ended
at mastered after 77 messages and at the cap. Missed: coverage (both Bluffers at 0.70), grounding (one session at 0.92),
leaks (worst 0.92), planted beliefs (one of two not found in aie5), one repeated question, and messages to mastery.

Round 8: lessons didn't loosen the bar: 0 wrong answers graded correct, 0 contradictions, no Bluffer reached mastery, and
both planted beliefs were found. Experts took 29 and 33 messages (34 and 36 in round 7), Misconceptions 46 and 52 (42 and
38). One Novice reached mastered after 73 messages, the other hit the cap with no gap open. Missed: coverage (one Bluffer at
0.50), leaks (worst 0.91, a Novice), grading (one Bluffer at 0.81), one turn with two questions, two repeated questions
in one Bluffer session, and messages to mastery.
After round 8 the owner found Learn too strict and the same skill far better in a Codex terminal. What differed: the
model (gpt-6.3-astra, not gpt-6.1-terra), the whole chapter and conversation in view, and no app dictating each question.
Learn first moved to astra with a dozen lines around the skill, then (2027-01-01) became that plain session. Levels are
now the tutor's own judgment, likely less strict than the app's rules. No eval covers this version.

## Where your data lives

Chunks of your sources' text, the source list and your quiz history live in the `tutor` schema of the Supabase
database named by `DATABASE_URL`. Captured pages, the browser profile with your login, your PDFs, eval cases and
eval runs stay on this machine in the gitignored `agents/tutor/data/` of the checkout you run from. A worktree's
`data/` is deleted with the worktree: run live commands from the main checkout, or move `data/` there before
removing the worktree. Nothing derived from your sources goes in git: tests use invented text.
