# Implementation Plan: User-Managed Projects & Knowledge Base

Implements [design-doc-projects-kb.md](design-doc-projects-kb.md) (rev 4.1). Section numbers (§) point into it.
Each step is one PR off `main`. A step is done only after it is merged, deployed and has passed the live e2e
check below.

## Estimate (revised after step 1, 2026-12-19)

The design doc (§9.1) estimated 28–41 working days. Step 1, estimated at 2–3 days, took about **1 hour of wall
clock** from "start" to verified live, plus the eval run:

| Phase of step 1 | Actual |
|---|---|
| Build (backend and frontend Opus subagents in parallel, tests first; ~360k subagent tokens) | 11 min (frontend 5 min) |
| Review, all test suites, read-only two-turn check on the real model | ~15 min |
| Waiting on owner approvals (prompt, model check, deploy) | ~20 min (the rest of the hour) |
| Deploy: Daytona image build, migrate, secrets, merge, Amplify (2 min) | ~10 min |
| Live e2e (4 checks, 3 model turns) | ~5 min |
| Judged and answer evals (73 cases, Codex $0, $0.00006 embeddings) | ~11 min |

Writing code is no longer the bottleneck. What sets the pace now: owner decisions (prompts, designs, deploys),
anything touching real user data, design review loops, and eval-and-fix rounds. Revised per step, as working time
for Claude plus the owner's review (one data point, so treat as a range, not a promise):

| Step | Design-doc estimate | Revised | What dominates |
|---|---|---|---|
| 0. Socratic prototype | 0.5–1 day | **done** (PR #56, findings await owner review) | Owner decisions on the Learn prompt and level rules gate step 4 |
| 1. Chips and quiz mode | 2–3 days | **~1 h actual** + evals | Approvals |
| 2. Per-user projects | 5–7 days | 1–1.5 days | Migration rehearsal on a copy of real data, two-user security suite, owner sets up CAPTCHA and email confirmation |
| 3. New shell | 6–9 days | 1.5–2.5 days | Design review rounds with the owner at 3 widths; many screens |
| 4. Learn mode | 6–9 days | 1.5–3 days | Eval-and-fix rounds (40 simulated sessions each) until §8.2 targets hold |
| 5. PDF uploads | 4–5 days | 0.5–1 day | Storage security tests, parser subprocess |
| 6. Links | 2–4 days | 0.5–1 day | Playwright in the Daytona image, SSRF guard and proxy tests |
| 7. Hardening | 2–3 days | 0.5 day + DNS wait | Resend domain verification (owner) |
| **Total** | **28–41 days (6–8 weeks)** | **~6–10 working days (about 2 weeks)** | |

Running steps in parallel sessions (0 beside 1–3; 5 beside 4; 6 beside 7) could shorten it to 5–7 days. The
biggest risks to this estimate are unchanged: the step 2 migration (real user data) and how many rounds Learn mode
needs to meet its eval targets.

## Ground rules

- **TDD.** Every step starts with failing tests: `agents/tutor/tests` (pytest, local Docker Postgres +
  PostgREST, see the README Setup), `supabase/functions/_shared/*_test.ts` (Deno), `web/tutor/src/**/*.test.tsx`
  (Vitest) and `web/tutor/e2e` (Playwright against `e2e/fake-supabase.ts`).
- **Both store transports.** Every new SQL function goes into `functions.sql`, and `store.local` and `store.rest`
  both get tested (the `test_rest.py` pattern).
- **Agent prompts and tools need Yichi's sign-off before they change** (Hint and I don't know rules, suggestions,
  the Learn prompt). Each PR shows the prompt diff separately.
- **Evals.** Steps 1, 2 and 4 re-run the judged evals and record accuracy, time and cost in the README. Running
  them costs money, so ask first.
- **Design.** Keep the existing visual language: paper, ink, graphite, pine and a highlighter accent, Newsreader
  serif headings, Geist UI text, highlighter citation chips. New screens use the shadcn/Radix primitives already in
  `components/ui`. The `frontend-design` skill guides step 3 and step 4 screens. Every screen gets checked at
  phone, tablet and desktop widths in the local preview (`localhost:5173`) before the PR.

## Deploy and live e2e (after every step)

A step touches up to four places. Each deploy below is outward-facing, so ask before running it:

| Piece | How it ships |
|---|---|
| Web app | Merge to `main` → Amplify job (check with `aws amplify list-jobs …`, CLAUDE.md) |
| Database | `uv run --env-file <main>/.env tutor migrate` (shared Supabase DB, run once, rehearsed on a copy first in step 2) |
| Edge Functions | `supabase functions deploy tutor-turn tutor-wake [tutor-index tutor-cleanup]` |
| Agent server | `uv run python -m agents.tutor.deploy.daytona create` (new image from the merged commit) |

**Live e2e on https://main.d1bdtuu1pmh5v9.amplifyapp.com**, in Chrome, signed in as `test@example.com`. Every chat message
costs money, so each run sends at most **3 short messages**. Each step adds its checks to a running checklist and
re-runs the earlier ones that don't send messages:

| After step | Live checks |
|---|---|
| 1 | Send one message → follow-up chips appear; click "Quiz me on one idea" → quiz card, no chips, 3 buttons; **Hint** → hint, question still open; **End quiz** → fixed reply, no model call (Network tab shows a fast response) |
| 2 | Project picker shows only your own projects (both copies); old chats and quiz history are there; a fresh test sign-up gets only *Agentic System Design* |
| 3 | Lands on Chats; sidebar nav; docked chat on KB (minimize, expand, resize); KB lists 11 lessons; hide + restore a lesson; Profile shows usage; phone and tablet widths |
| 4 | Learn page shows chapters; start one; diagnostic question with buttons; skill map renders; resume after reload |
| 5 | Upload a small PDF → Pending → Indexing → Ready; download it; delete it; limits text in the KB header |
| 6 | Add one public link → Ready; Refresh; an `http://` link is refused in the dialog |
| 7 | Settings shows the 45-day rule and Delete my account (don't run it on the real account) |

Results (pass/fail per check, screenshots of failures) go in the PR description.

---

## Step 0 — Socratic eval prototype (separate session, no app code)

§8.2 Process step 1. Runs in its own session in parallel with step 1. Output: a findings list and draft Learn
prompt for Yichi's review. Step 4 depends on it.

## Step 1 — Chips and quiz mode (done: PR #55, live 2026-12-19)

**Backend**
1. **Spike** (½ day): structured output `TutorTurn { reply, suggestions }` vs a trailing delimited block. Measure
   on 5 judged cases (latency, tokens, chips grounded). Pick one; if structured, update the `chat_messages` view.
2. `db.py` `SCHEMA` + `migrate()`: `chats.turn_state jsonb`, `activity_log` table, daily cap counts today's `turn`
   rows; drop `usage` (§4.2 C). Rewrite the daily-cap part of `claim_chat`/`append_history` in `functions.sql`.
3. `agent.py`: `Deps` gets `quiz_started`, `graded` flags, set only on tool success (§5.8). Prompt rules for Hint and I don't
   know (**needs sign-off**).
4. `server.py`: `TurnIn` gets `via` and `button` (`idk|hint|end_quiz`), `text` optional when `button` is set.
   Server writes the fixed button text. `end_quiz` makes no model call. Free buttons are accepted only while a question
   is open, and Hint only once per question. Response adds `mode`, `suggestions`, `quiz_section` (§5.7). Suggestions are validated to ≤3 and ≤80 characters.
5. `supabase/functions/_shared/agent.ts`: forward `via` and `button` (validated enum) as well as `text`.

**Frontend**
6. `lib/send.ts` returns the full turn result and takes `{ via, button }`.
7. `ChatPane.tsx`: chips under the latest reply, saved through `turn_state` and loaded with the chat. Quiz card:
   accent left border, "Quiz · {section}" eyebrow, "Type your answer…" placeholder, **I don't know / Hint / End
   quiz** buttons. `ChatPane.tsx` is 349 lines, so move chips and the quiz card into `components/TurnActions.tsx`.

**Tests**: one server test per row of the §5.8 table (both transports); button abuse (button while no question
is open, a second Hint); `ChatPane.test.tsx` for chips/quiz rendering; Playwright flow with fake-supabase.
**Gate**: judged evals unchanged.

## Step 2 — Per-user projects, backend (~5–7 days, riskiest)

1. Schema §4.2 A (projects, sources and chunks columns, the version index) and B (`kind`, `learn_source_id`,
   `learn` columns land now so step 4 needs no migration).
2. RLS and grants §4.5: revoke-all then allow-list; `limit_value`, `use_allowance`, per-user advisory lock.
3. RPCs: `ensure_starter_projects`, `touch_activity`, `copy_template`, `start_from_template`, `create_project`,
   `hide_source`, `restore_starter_sources`, `my_usage`, `capacity_paused`.
4. Search functions (`catalog`, `search_candidates`, `mastery`, `quiz_material`, `section_ref`) get the version join,
   the hidden filter and an owner check (§4.3). Collection alias and citation trim in `agent.py`.
5. CLI: `tutor ingest --template <slug>`, and a split of Hello Interview into 11 lesson sources.
6. **Migration** §4.6 as one SQL script: rehearse on a `pg_dump` copy loaded into local Docker, compare per-user
   chat and attempt counts, then run on Supabase (**ask first**).
7. Supabase Auth: CAPTCHA and email confirmation (dashboard, Yichi). In-app notice of the new limits.
8. Frontend: `listProjects` reads own rows; shell calls `ensure_starter_projects()` on load.

**Tests**: two-user security suite (`tests/test_security.py`): every table and RPC, read/write/update/delete of the
other user's rows. Seeding is idempotent under parallel calls. Migration test on a fixture with 2 users.
**Gate**: security suite and evals unchanged.

## Step 3 — New shell (~6–9 days)

Routes (§3.2.5) in `lib/route.ts` with prefix matching. New files, each focused:

| File | What |
|---|---|
| `components/shell/Sidebar.tsx` | Brand, collapse to icon rail, project switcher, nav, footer |
| `components/shell/ProjectSwitcher.tsx` | List, rename, delete with counts, Start from … |
| `components/shell/DockedChat.tsx` | Docked chat: minimize to a pill, expand, resize 320–560 px, remembered in localStorage |
| `lib/chat-state.ts` | One per-project chat state shared by the Chats page and the docked chat |
| `pages/Chats.tsx` | Thread list + ChatPane (from today's Dashboard) |
| `pages/KnowledgeBase.tsx` | Groups, filter, row actions matrix §3.3, hide/restore |
| `pages/Profile.tsx`, `pages/Settings.tsx` | Four limits with "left" wording §4.5.1; docked-chat prefs; Contact the founder |
| `lib/limits.ts` | The one 429 shape → one message format |

Project starter prompts (§3.6.1) and per-user message limit (`claim_chat` → `use_allowance`). Plan is shown as
"Coming soon". **Design pass**: mock the shell in the local preview first, screenshot at 3 widths, get Yichi's OK,
then build the remaining pages.
**Tests**: Playwright: new user lands on Chats; hide → restore keeps quiz history; limit message at 100.

## Step 4 — Learn mode (~6–9 days)

Needs step 0's reviewed prompt. `start_learn_session` RPC; Learn agent (separate prompt, `set_subskills`,
`record_check`, `set_phase`, search locked to the chapter); **level rules in Python** (`agents/tutor/learn.py`, pure
functions, unit-tested against every rule in §3.7.3); `/turn` returns `learn`. UI: `pages/Learn.tsx`
(chapter list with mastery bars), `components/SkillMap.tsx`, Learn buttons. Then `evals.py --kind socratic` and
iterate until the §8.2 targets are met.

## Step 5 — PDF uploads (~4–5 days)

`kb-files` bucket and policies (§4.4); `sources` insert policy with `can_add_source`; `tutor-index` Edge Function
(signed URLs, path built server-side); `/index` + `BackgroundTasks`; parser subprocess with the no-bookmark
fallback (§5.2); `claim_source` / `reserve_source_bytes` / `stage_source_chunks` / `commit_source_index` with the
lease; starter-prompt refresh; New project dialog; Add Sources dialog; downloads; 3 s polling.
**Tests**: two-user Storage tests; lease takeover; version swap atomicity; `too_big` before embedding.

## Step 6 — Links (~2–4 days)

SSRF guard (`agents/tutor/fetch.py`) with tests first, then `trafilatura` → Playwright render → crawl agent,
guarding proxy for the browser, snapshot upload, Refresh. Link and SSRF evals (§8.2).

## Step 7 — Hardening (~2–3 days, within 38 days of step 2)

`tutor-cleanup` (cron secret, warning email via Resend, 45-day deletion with the safety caps, orphans and stuck
uploads), Auth custom SMTP, capacity alerts and 95% pause, Delete my account. Yichi verifies the Resend domain
early (during step 2).

---

## Open items for Yichi before step 1

1. Approve running step 0 in a separate session now.
2. Live and local e2e run as `test@example.com` (Yichi signs it in once in Chrome and in the preview pane; Claude
   never types the password). Step 2's new-user check needs a fresh sign-up, which Yichi creates.
3. Prompt changes for Hint and I don't know (step 1.3) will come to you as a diff before they merge.
