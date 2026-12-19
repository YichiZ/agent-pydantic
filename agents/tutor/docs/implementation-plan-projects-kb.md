# Implementation Plan: User-Managed Projects & Knowledge Base

Implements [design-doc-projects-kb.md](design-doc-projects-kb.md) (rev 4.1). Section numbers (§) point into it.
Each step is one PR off `main`. A step is done only after it is merged, deployed and has passed the live e2e
check below.

## Status (2026-12-19)

| Step | State | PRs |
|---|---|---|
| 0. Socratic prototype | **Done.** Decisions recorded (see Step 4) | #56 |
| 1. Chips and quiz mode | **Done**, live | #55, #57 (evals) |
| 2. Per-user projects | **Done**, live; production migrated (backup kept) | #58, #59 (citation fix) |
| 3. New shell | Building: backend done and rehearsed on a production copy; frontend in progress | — |
| 4. Learn mode | Next, in parallel with 5 and 7 | — |
| 5. PDF uploads | Next, in parallel with 4 and 7 | — |
| 6. Links | SSRF guard being built ahead (branch `claude/step6-ssrf-guard`); the rest after step 5 | — |
| 7. Hardening | Next, in parallel with 4 and 5. **Deadline 2027-01-26** (38 days after step 2 went live) | — |

## Estimate (revised after steps 1 and 2)

The design doc (§9.1) estimated 28–41 working days. Measured so far:

| Step | Design-doc estimate | Actual (start to verified live) | What took the time |
|---|---|---|---|
| 1 | 2–3 days | ~1 h + 11 min evals | Approvals (~20 min), build (11 min) |
| 2 | 5–7 days | ~1.25 h + 11 min evals | Backend build (16 min), migration rehearsal and production backup, one live bug found and fixed |

Writing code is not the bottleneck. What sets the pace: review of each builder's work, rehearsing migrations on a
copy of production, deploys (one at a time), live checks, and eval-and-fix rounds. Remaining steps:

| Step | Design-doc estimate | Revised | What dominates |
|---|---|---|---|
| 3. New shell | 6–9 days | 2–4 h | Many screens; design self-review at 3 widths |
| 4. Learn mode | 6–9 days | 0.5–1.5 days | Eval-and-fix rounds until the §8.2 Socratic targets hold |
| 5. PDF uploads | 4–5 days | 3–6 h | Storage security tests, parser subprocess, Supabase Storage setup |
| 6. Links | 2–4 days | 2–4 h | Playwright in the Daytona image, crawl agent, link evals |
| 7. Hardening | 2–3 days | 2–4 h + Resend DNS (owner) | The clean-up job's safety caps; emails wait on the domain |
| **Total** | **28–41 days** | **about 2–3 working days from here** | |

## How the remaining steps run

Steps 4, 5 and 7 are built **at the same time**, each by its own builder in its own git worktree and branch, all
cut from `main` after step 3 merges. Step 6 builds on step 5's upload pipeline, so it goes last; its SSRF guard
(`agents/tutor/fetch.py`, standalone) is built ahead.

What stays **one at a time**, in the order the PRs are ready: review, rebase on `main`, full test suites,
migration rehearsal on a fresh production copy, deploy, live e2e. There is one production database and one agent
sandbox, so two deploys must never overlap.

Expected friction: all steps add to `db.py`, `functions.sql` and the security tests. They are separate additions,
so conflicts are mechanical, but each PR after the first is rebased and fully re-tested before it merges.

## Ground rules

- **TDD.** Every step starts with failing tests: `agents/tutor/tests` (pytest, local Docker Postgres +
  PostgREST, see the README Setup), `supabase/functions/_shared/*_test.ts` (Deno), `web/tutor/src/**/*.test.tsx`
  (Vitest) and `web/tutor/e2e` (Playwright against `e2e/fake-supabase.ts`).
- **Both store transports.** Every new SQL function goes into `functions.sql`, and `store.local` and `store.rest`
  both get tested (the `test_rest.py` pattern).
- **Security tests gate every step that adds a table grant, RPC or Storage path** (`tests/test_security.py`, two
  users: read, write, update and delete of the other user's rows and files).
- **Agent prompts and tools.** Changes the design doc specifies are made without waiting (Yichi's standing approval,
  2026-12-19); each PR lists them in a "Prompt and tool changes" section for review after merge. Anything not in
  the design doc still goes to Yichi first.
- **Evals.** Steps 2, 4, 5 and 6 re-run the judged and answer evals (Codex, $0) and record accuracy, time and cost
  in the README. Step 4 adds the Socratic evals; step 6 the link and SSRF evals.
- **Spending.** Up to $5 per step on paid calls (live turns, embeddings, uploads) without asking; the PR reports
  the actual cost.
- **Design.** Keep the existing visual language: paper, ink, graphite, pine and a highlighter accent, Newsreader
  serif headings, Geist UI text, highlighter citation chips, shadcn/Radix primitives from `components/ui`. The
  `frontend-design` skill guides new screens. Builders screenshot every new screen at 1440×900, 834×1112 and
  390×844; the PR links the screenshots and Yichi can object after the fact.

## Deploy and live e2e (after every step)

| Piece | How it ships |
|---|---|
| Database | Back up (`pg_dump --schema=tutor` into the main checkout's `agents/tutor/data/backups/`, gitignored), rehearse `migrate` on a copy loaded into local Docker and compare per-user counts, then `uv run --env-file <main>/.env python -m agents tutor migrate` |
| Agent server | `python -m agents.tutor.deploy.daytona create --branch <PR branch>` builds a new sandbox; then point the Edge Functions at it (`supabase secrets set DAYTONA_SANDBOX_ID=…`) right after the migration, and delete the old sandbox once the live check passes |
| Edge Functions | `supabase functions deploy <name>` for any that changed (new in step 5: `tutor-index`; step 7: `tutor-cleanup`) |
| Web app | Merge to `main` (CI `test` must pass) → Amplify job (`aws amplify list-jobs …`, CLAUDE.md) |

Order: sandbox build → backup → migrate → switch sandbox → merge → Amplify → live e2e. The deploy secrets
(`TUTOR_SECRET`, agent token) live in a private file outside the repo; if it's gone, mint new ones (README "Deploy").

**Live e2e on https://main.d1bdtuu1pmh5v9.amplifyapp.com**, in Chrome, as `test@example.com`. Claude never types a
password: it signs Chrome in with a one-time link from the Supabase Admin API (`generate_link`, type `magiclink`).
New-user and two-user checks use throwaway accounts made the same way (confirmed, no password) and deleted
afterwards. At most **3 short messages** per run. Each step adds its checks and re-runs the earlier ones that send no
message:

| After step | Live checks | Result |
|---|---|---|
| 1 | One message → chips; "Quiz me on one idea" → quiz card, no chips, 3 buttons; **Hint** → hint, question open; **End quiz** → fixed reply, no model call | Pass |
| 2 | Picker shows only own projects; old chats there; lesson citations render as chips; a throwaway new user gets only *Agentic System Design* (11 lessons) | Pass (citation bug found and fixed, #59) |
| 3 | Lands on Chats with 3 + 2 starter prompts; sidebar nav; docked chat on KB (minimize, expand, resize); KB lists 11 lessons; hide + restore a lesson; Profile shows the four limits; message count under the input; phone and tablet widths | |
| 4 | Learn page shows chapters with mastery bars; start one; diagnostic question with buttons; skill map renders; resume after reload | |
| 5 | **New project**; upload a small PDF → Pending → Indexing → Ready; ask about it; download it; delete it; space limits in the KB header | |
| 6 | Add one public link → Ready; Refresh; an `http://` link and a private address are refused | |
| 7 | Settings shows the 45-day rule and **Delete my account** (run it on a throwaway account only); clean-up dry run | |

Results go in the PR description.

---

## Step 0 — Socratic eval prototype (done, #56)

Findings in `socratic-prototype-findings.md`. Decisions are under Step 4.

## Step 1 — Chips and quiz mode (done, #55)

Trailing `<suggestions>` block (stripped before saving); quiz state from tool flags, never from reply text;
`TurnIn` takes `text` or `button` (`idk`, `hint`, `end_quiz`); `chats.turn_state`; `activity_log` replaced the
`usage` table; chips and quiz card in `components/TurnActions.tsx`. Evals unchanged (agentic judged 0.91, AI
Engineering 0.75, answer 5/6).

## Step 2 — Per-user projects (done, #58 and #59)

**Shipped:** templates (ownerless projects with `template_slug`); `copy_template` (SQL copy, no re-embedding);
Hello Interview split into 11 lesson sources with `meta.collection` and `meta.sort_order`; the one-time migration
(chats and quiz attempts moved to each user's own copies, guarded, rolls back on any per-user count change);
`ensure_starter_projects`, `touch_activity`, `capacity_paused`; RLS for own projects only; search with the version
join and hidden/non-ready filters; collection alias for search and quiz; lesson citations keep a ` › ` so the web
app renders them as chips (#59); seed on load in the web app; Turnstile CAPTCHA wired but off until its keys exist.

**Results:** production per-user chat and attempt counts identical before and after; two-user security suite
passes; evals unchanged (agentic 0.91, citations 29/33; AI Engineering 0.75; answer 5/6). The judged eval's citation
check had to learn that a lesson is its own source (fixed in step 3's PR).

**Moved to later steps:** `start_from_template`, `hide_source`, `restore_starter_sources`, `my_usage`,
`limit_value`, `use_allowance` (step 3); `create_project` (step 5); the search functions' own owner check (§4.3,
defence in depth; today ownership is enforced by `claim_chat` and the chat insert policy) and the in-app notice of
the new limits (step 7, see the gap list below).

## Step 3 — New shell (in progress)

**Backend (done, not merged):** browser `SELECT` on `sources` (12 named columns, own projects); `meta.passages`
(backfilled, kept by copy and ingest); `hide_source`, `restore_starter_sources`, `start_from_template`
(`ai-engineering` only for users marked `legacy`, the two migrated in step 2), `my_usage`; per-user monthly message
limit (100) through `use_allowance` inside `begin_turn`, `/turn` answers 429 with the §4.5.1 shape and the Edge
Function passes it through; free buttons never count; starter prompts on both templates and existing copies.
Rehearsed on a production copy: counts unchanged, re-run is a no-op.

**Frontend (building):** shell per §3.2 (sidebar with icon rail, project switcher with rename, delete with counts
and Start from …, Chats page, docked chat on KB/Plan/Settings/Profile, Knowledge Base list per §3.3 with
hide/restore, Profile with the four limits, Settings, Plan "Coming soon"); one chat state per project shared by both
chat surfaces; "N of 100 messages left this month" under the input; the quiz look stays on the question after
**Hint** (step 1 bug). Learn shows "Coming soon" until step 4.

**Not in step 3:** New project and Add Sources (step 5), Delete my account (step 7).
`restore_starter_sources` only un-hides rows; re-adding template sources that are missing (§4.6) waits until
something can remove a starter row (nothing can today).

**Tests:** Playwright: new user lands on Chats with 5 starters; hide → restore; docked chat shares the thread and
Expand carries the draft; limit at 100 disables the input while quiz buttons work; rename and delete; phone drawer.

## Step 4 — Learn mode

**Decided (Yichi, 2026-12-19, on #56):** use the prototype's proposed Learn prompt (findings §5) and server rules
(findings §6). Option F8(a): one integrative answer may count for up to 2 subskills, so experts can finish in ≤ 15
messages. The remaining 24 simulated sessions are skipped; this step re-tests every finding on the production model.

**Build:** `start_learn_session` RPC; Learn agent (separate prompt; tools `set_subskills`, `record_check` with 1–2
subskills, `set_phase`; search locked to the chapter); **level rules in Python** (`agents/tutor/learn.py`, pure
functions, unit-tested against every rule in §3.7.3 and findings §6); `/turn` returns `learn`; Learn turns use the
message allowance. UI: `pages/Learn.tsx` (chapter list with mastery bars), `components/SkillMap.tsx`, Learn
buttons; Learn nav item enabled.

**Evals:** `evals.py --kind socratic` (simulated learners, tutor and judge on Codex), iterate until the §8.2
targets hold on both projects. Record accuracy, time and cost.

## Step 5 — PDF uploads

`kb-files` bucket and policies (§4.4); `sources` insert policy with `can_add_source`; `tutor-index` Edge Function
(signed URLs, path built server-side); `/index` + `BackgroundTasks`; parser subprocess with the no-bookmark
fallback (§5.2); `claim_source` / `reserve_source_bytes` / `stage_source_chunks` / `commit_source_index` with the
lease; `create_project` with the monthly allowance; starter-prompt refresh; New project dialog; Add Sources
dialog; downloads; 3 s polling; uploads pause at 95% of Storage.
**Tests:** two-user Storage tests; lease takeover; version swap atomicity; `too_big` before embedding.

## Step 6 — Links

SSRF guard (`agents/tutor/fetch.py`, built ahead on `claude/step6-ssrf-guard`), then `trafilatura` → Playwright
render → crawl agent, guarding proxy for the browser, snapshot upload, Refresh. Link and SSRF evals (§8.2).

## Step 7 — Hardening (deadline 2027-01-26)

`tutor-cleanup` (cron secret, day-38 warning email via Resend, 45-day deletion with the safety caps, orphan files
and stuck uploads), Auth custom SMTP, capacity alerts at 80% and the 95% pause, **Delete my account**
(`delete_my_account()` writes a request the clean-up job acts on). The first warning emails are due 38 days after
step 2 went live, so this step must be live by then; if the Resend domain isn't verified in time, the job ships
with deletion **off** and warnings logged only, so no account is deleted without its warning.

## Gaps to close (found while building)

| Gap | Where it goes |
|---|---|
| In-app notice to existing users about the new limits (§9 step 2) | Step 3 if it fits, else step 7 |
| Search functions' own owner check (§4.3) | Step 7 |
| `restore_starter_sources` re-adding missing template rows (§4.6) | When anything can delete a starter row |

## Owner items (Yichi)

| Item | Needed by | State |
|---|---|---|
| Cloudflare Turnstile keys (site key in Amplify, secret in Supabase Auth) | Any time; sign-up stays open until then | Open |
| Supabase Auth email confirmation setting | With Turnstile | Open |
| Resend domain for lifeopsapp.com (DNS) and a `support@` address | Step 7 warning emails | Open |
| `VITE_SUPPORT_EMAIL` | Contact the founder link | Done (yichi@lifeopsapp.com) |
| Learn prompt and level rules | Step 4 | Done (#56) |
