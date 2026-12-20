# Implementation Plan: User-Managed Projects & Knowledge Base

Implements [design-doc-projects-kb.md](design-doc-projects-kb.md) (rev 4.1). Section numbers (§) point into it.
Each step is one PR off `main`. A step is done only after it is merged, deployed and has passed the live e2e
check below.

## Status (2026-12-20): all steps live

| Step | State | PRs |
|---|---|---|
| 0. Socratic prototype | **Done.** Decisions recorded (see Step 4) | #56 |
| 1. Chips and quiz mode | **Done**, live | #55, #57 (evals) |
| 2. Per-user projects | **Done**, live; production migrated (backup kept) | #58, #59 (citation fix) |
| 3. New shell | **Done**, live | #60 |
| 4. Learn mode | **Live as Beta**: 8 of 18 §8.2 targets after 3 eval rounds (owner's call: ship as Beta). Eval-round prompt fixes listed in #66 for review | #66 |
| 5. PDF uploads | **Done**, live | #62 |
| 6. Links | **Done**, live. The page fetch moved to `tutor-index` on Supabase Edge: Daytona stays on its free tier, which reaches only a few hosts (owner's decision). No browser render or crawl agent, so JavaScript-only pages fail as "may need a login or JavaScript" | #63, #64, #65 |
| 7. Hardening | **Done**, live. Clean-up job scheduled daily 03:00 UTC with sending off, so it acts only on deletion requests and files until the Resend domain is verified. `never_delete`: test@example.com only (owner's call) | #61 |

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
| 4. Learn mode | 6–9 days | 0.5–1.5 days | Eval-and-fix rounds until the §8.2 Socratic targets hold (at most 3 rounds, then Yichi decides) |
| 5. PDF uploads | 4–5 days | 3–6 h | Storage security tests, parser subprocess, Supabase Storage setup |
| 6. Links | 2–4 days | 2–4 h | Playwright in the Daytona image, crawl agent, link evals |
| 7. Hardening | 2–3 days | 2–4 h + Resend DNS (owner) | The clean-up job's safety rules; emails wait on the domain |
| **Total** | **28–41 days** | **about 2–3 working days from here** | |

## How the remaining steps run

Steps 4, 5 and 7 are built **at the same time**, each by its own builder in its own git worktree and branch, all
cut from `main` after step 3 merges. Step 6 builds on step 5's upload pipeline, so it goes last; its SSRF guard
(`agents/tutor/fetch.py`, standalone) is already built.

What stays **one at a time**, in the order the PRs are ready: review, rebase on `main`, full test suites,
migration rehearsal on a fresh production copy, deploy, live e2e. There is one production database and one agent
sandbox, so two deploys must never overlap.

**Deploy gate:** `migrate` and the sandbox build run only from a branch that contains the current `origin/main`
(`git merge-base --is-ancestor origin/main HEAD`). `functions.sql` is applied whole and revokes every grant it
doesn't make, so migrating from a stale branch would drop or un-grant another step's functions in production.

**Contracts fixed before branching** (each builder's brief repeats the ones that touch it):

| Between | Contract |
|---|---|
| All | `functions.sql` drops every function in the schema and has one `GRANT` line per function (done in step 3), so new functions are pure additions. New tables and columns go in guarded `MIGRATION` steps appended at the end. Each step adds its own test file rather than growing a shared one. |
| 4 and 5 | Step 4 touches only `/turn` (new `TurnIn.button` values, the `learn` response field) and adds `learn.py`; step 5 adds only `/index` and indexing modules. New `Store` methods only, no changed signatures. |
| 5 and 7 | Step 5 owns `capacity_paused()` growing to Storage at 95% and expiring its own stuck pending sources (older than 30 min) in `claim_source` / `can_add_source`, so they stop holding space before step 7 exists. Step 7 owns the 80% alert and the clean-up job, which must work whether or not the `kb-files` bucket exists yet. Bucket layout: `kb-files/{uid}/{source_id}.{pdf|md}`. |
| Web (4, 5, 7) | Learn's nav item and route already exist (disabled); step 4 enables them. Step 5 adds **New project** to the switcher and **Add Sources** to the Knowledge Base header. Step 7 adds a danger zone at the bottom of Settings. Fake-backend handlers for a feature go in their own block in `e2e/fake-supabase.ts`. Conflicts in these shared files are expected to be mechanical. |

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
- **Evals.** Steps 2–6 re-run the judged and answer evals (Codex, $0) and record accuracy, time and cost in the
  README. Step 4 adds the Socratic evals; step 6 the link and SSRF evals.
- **Spending.** Up to $5 per step on paid calls (live turns, embeddings, uploads) without asking; the PR reports
  the actual cost.
- **Design.** Keep the existing visual language: paper, ink, graphite, pine and a highlighter accent, Newsreader
  serif headings, Geist UI text, highlighter citation chips, shadcn/Radix primitives from `components/ui`. The
  `frontend-design` skill guides new screens. Builders screenshot every new screen at 1440×900, 834×1112 and
  390×844; the PR links the screenshots and Yichi can object after the fact.

## Deploy and live e2e (after every step)

| Piece | How it ships |
|---|---|
| Database | Back up (`pg_dump --schema=tutor` into the main checkout's `agents/tutor/data/backups/`, gitignored), rehearse `migrate` on a fresh copy loaded into local Docker and compare per-user counts, then `uv run --env-file <main>/.env python -m agents tutor migrate` |
| Agent server | `python -m agents.tutor.deploy.daytona create --branch <PR branch>` builds a new sandbox; point the Edge Functions at it (`supabase secrets set DAYTONA_SANDBOX_ID=…`) right after the migration; delete the old sandbox once the live check passes |
| Edge Functions | `supabase functions deploy <name>` for any that changed (new in step 5: `tutor-index`; step 7: `tutor-cleanup`) |
| Web app | Merge to `main` (CI `test` must pass) → Amplify job (`aws amplify list-jobs …`, CLAUDE.md) |

Order: deploy gate → sandbox build → backup → migrate → switch sandbox → merge → Amplify → live e2e. The deploy
secrets (`TUTOR_SECRET`, agent token) live in a private file outside the repo; if it's gone, mint new ones (README
"Deploy").

**Live e2e on https://main.d1bdtuu1pmh5v9.amplifyapp.com**, in Chrome, as `test@example.com`. Claude never types a
password: it signs Chrome in with a one-time link from the Supabase Admin API (`generate_link`, type `magiclink`).
New-user and two-user checks use throwaway accounts made the same way (confirmed, no password) and deleted
afterwards. At most **3 short messages** per run. Each step adds its checks and re-runs the earlier ones that send no
message:

| After step | Live checks | Result |
|---|---|---|
| 1 | One message → chips; "Quiz me on one idea" → quiz card, no chips, 3 buttons; **Hint** → hint, question open; **End quiz** → fixed reply, no model call | Pass |
| 2 | Picker shows only own projects; old chats there; lesson citations render as chips; a throwaway new user gets only *Agentic System Design* (11 lessons) | Pass (citation bug found and fixed, #59) |
| 3 | Existing user sees the one-time notice; lands on Chats with 3 + 2 starter prompts; sidebar nav; docked chat on KB (minimize, expand, resize); KB lists 11 lessons; hide + restore a lesson; Profile shows the four limits; message count under the input; phone and tablet widths; a throwaway new user sees no notice | |
| 4 | Learn page shows chapters with mastery bars; start one; diagnostic question with buttons; skill map renders; resume after reload | |
| 5 | **New project**; upload a small PDF → Pending → Indexing → Ready within the target; ask about it; **Learn lists its chapters**; download it; rename; delete it (file gone from Storage); space limits in the KB header | |
| 6 | Add one public link → Ready; Learn lists it; Refresh; an `http://` link and a private address are refused | |
| 7 | Settings shows the 45-day rule and **Delete my account** (run it on a throwaway account only); clean-up dry run on a production copy | |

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
check had to learn that a lesson is its own source (fixed in step 3's PR; scores re-computed from the saved answers).

**Moved to later steps:** `start_from_template`, `hide_source`, `restore_starter_sources`, `my_usage`,
`limit_value`, `use_allowance` and the in-app notice (step 3); `create_project` (step 5); the search functions' own
owner check (§4.3, defence in depth; today ownership is enforced by `claim_chat` and the chat insert policy) (step 7).

## Step 3 — New shell (built, shipping)

**Backend:** browser `SELECT` on `sources` (12 named columns, own projects); `meta.passages` (backfilled, kept by
copy and ingest); `hide_source`, `restore_starter_sources`, `start_from_template` (`ai-engineering` only for users
marked `legacy`, the two migrated in step 2), `my_usage`; per-user monthly message limit (100) through
`use_allowance` inside `begin_turn`, `/turn` answers 429 with the §4.5.1 shape and the Edge Function passes it
through; free buttons never count; starter prompts on both templates and existing copies; `functions.sql` drops
every function in the schema and grants one per line (for parallel steps). Rehearsed on a production copy: counts
unchanged, re-run is a no-op.

**Frontend:** shell per §3.2 (sidebar with icon rail, project switcher with rename, delete with counts and Start
from …, Chats page, docked chat on KB/Plan/Settings/Profile, Knowledge Base list per §3.3 with hide/restore,
Profile with the four limits, Settings, Plan "Coming soon"); one chat state per project shared by both chat
surfaces (they are one mounted `ChatPane`); "N of 100 messages left this month" under the input; the quiz look stays
on the question after **Hint**; the one-time notice to existing users of the new limits and the 45-day rule (§4.6
item 8). Learn shows "Coming soon" until step 4.

**Deviations, recorded:** the 200 reply from `/turn` has no `messages_left` (§5.7); the UI reads `my_usage()` after
each turn instead. The site-wide daily cap still answers 429 with a plain `{error}`; the UI shows that message as is.
`restore_starter_sources` only un-hides rows; re-adding missing template rows (§4.6) waits until something can
remove a starter row (nothing can today). "Last indexed" shows `created_at` until step 5 adds an indexed time.

**Not in step 3:** New project and Add Sources (step 5), Delete my account (step 7).

## Step 4 — Learn mode

**Decided (Yichi, 2026-12-19, on #56):** use the prototype's proposed Learn prompt (findings §5) and server rules
(findings §6). Option F8(a): one integrative answer may count for up to 2 subskills, so experts can finish in ≤ 15
messages. 4–8 subskills for chapters under ~6k words, up to 10 for long ones. The remaining 24 prototype sessions are
skipped; this step re-tests every finding on the production model.

**Build:** `start_learn_session` RPC; Learn agent (separate prompt; tools `set_subskills`, `record_check` with 1–2
subskills, `set_phase`; search locked to the chapter); **level rules in Python** (`agents/tutor/learn.py`, pure
functions, unit-tested against every rule in §3.7.3 and findings §6); `/turn` returns `learn`. Buttons (§5.7):
`idk` and `hint` while a Learn question is open (free), `just_tell_me`, `harder`, `easier` (counted), `start_over`
(no model call). UI: `pages/Learn.tsx` (chapter list with mastery bars), `components/SkillMap.tsx`, Learn buttons;
Learn nav item enabled.

**Evals** (`evals.py --kind socratic`, simulated learners, tutor and judge on Codex), following findings F10:
grading accuracy is measured against the checker's grade, not the simulated learner's self-label; the Novice learner
is limited to its knowledge ledger; any session with more than 3 knowledge leaks is re-run. At most 3 eval-and-fix
rounds; if the §8.2 targets still don't hold, the results go to Yichi with options. Until Yichi has hand-labelled 10
transcripts to calibrate the judge (§8.2 Process 5), the scores are marked provisional.

## Step 5 — PDF uploads

`kb-files` bucket and policies (§4.4); `sources` `INSERT` policy with `can_add_source`, plus `UPDATE (name)` and
`DELETE` on user rows (`template_source_id IS NULL`); storage path set by a trigger, never by the browser (§5.1);
`tutor-index` Edge Function (signed URLs, path built server-side); `/index` + `BackgroundTasks`; parser subprocess
with the no-bookmark fallback (§5.2); `claim_source` / `reserve_source_bytes` / `stage_source_chunks` /
`commit_source_index` with the lease; **Retry** for a failed source (§5.4); stuck pending sources expired here (see
contracts); the browser removes the Storage file after deleting a row (§5.5); `create_project` with the monthly
allowance; starter-prompt refresh; New project dialog; Add Sources dialog; downloads; 3 s polling;
`capacity_paused()` covers Storage at 95%.
**Tests:** two-user Storage tests and two-user tests for the new `sources` grants; lease takeover; version swap
atomicity; `too_big` before embedding; a test that the Daytona sandbox environment has no Supabase service or
Storage key.
**Target:** a 10-page PDF is Ready within 60 s of upload.

## Step 6 — Links

SSRF guard (`agents/tutor/fetch.py`, built on `claude/step6-ssrf-guard`; also send `Accept-Encoding: identity` so a
compressed page can't expand past the 5 MB cap in memory), then `trafilatura` → Playwright render → crawl agent,
guarding proxy for the browser, snapshot upload, Refresh. Link and SSRF evals (§8.2).

**Changed after merge (2026-12-19, owner's decision):** the Daytona free tier can't reach the open web, and the owner
keeps the free tier, so the `tutor-index` Edge Function fetches each link (`_shared/fetch.ts`, the SSRF guard ported to
Deno) and sends the page to `/index`, for adds and Refresh alike. `fetch.py`, `link_browser.py`, `guard_proxy.py`
and Chromium in the Daytona image are deleted; pages that need JavaScript, a cookie wall click or "Read more" fail as
`needs_login`. The link evals run the Deno fetch (`fetch_cli.ts`).

## Step 7 — Hardening (target 2027-01-26)

`tutor-cleanup` (cron secret, warning email via Resend, 45-day deletion with the safety caps, orphan files and stuck
uploads), Auth custom SMTP, capacity alert at 80% (step 5 owns the 95% pause), **Delete my account**
(`delete_my_account()` writes a request the clean-up job acts on), the search functions' own owner check (§4.3).

**Warning and deletion rules** (stricter than a literal reading of §4.7, so a late or broken email path can never
delete anyone unwarned):
- Warn every account at **38 days or more** of inactivity that has no current `warned_at`, not only those in the
  38–44-day window. Everyone's clock restarted when step 2 seeded them, so a window would skip anyone idle past day
  44 if this step ships late.
- Delete only accounts whose `warned_at` is at least 7 days old and that are still inactive.
- `warned_at` is written only after Resend accepts the email. Only a bounce for that address counts toward the
  "3 failed days" rule; a missing key, an unverified domain or a Resend outage never does.
- Until the Resend domain is verified, the job runs with sending and deletion **off** and logs who it would warn.
  So the target date is soft: shipping late delays deletions, it never skips warnings.
- **First run:** everyone's clock started on the same day, so the first eligible group is the whole idle population
  and would trip the ">20 accounts and >20%" brake. The first run needs the owner-approval flag, sends at most 50
  emails per run (check Resend's current daily cap), and is rehearsed as a dry run on a production copy: list the
  eligible set, confirm `never_delete` and premium accounts are excluded, confirm only `kb-files/{uid}/` is touched.
- `never_delete` set on test@example.com and on Yichi's own account before the first live run.

## Gaps to close (found while building)

| Gap | Where it goes |
|---|---|
| Search functions' own owner check (§4.3) | Step 7 |
| `restore_starter_sources` re-adding missing template rows (§4.6) | When anything can delete a starter row |
| A typed follow-up mid-quiz moves the quiz label to that reply (the question's position isn't saved in `turn_state`) | Open |
| Project starter prompts aren't refreshed when a source is deleted (they can ask about a removed PDF) | Open |
| The docked chat opens a new chat after a full reload instead of the last thread | Open |
| Learn: Expert messages to mastery 22–36 (target ≤15), false mastery on 1 subskill in 2 Bluffer sessions, one-question-per-turn worst 0.85 | Next Learn round, after the hand-labelled transcripts |
| Learn evals covered 4 of 8 chapters; Novice messages to mastery never measured | Next Learn round |

## Owner items (Yichi)

| Item | Needed by | State |
|---|---|---|
| Cloudflare Turnstile keys (site key in Amplify, secret in Supabase Auth) | Any time; sign-up stays open until then | Open |
| Supabase Auth email confirmation setting | With Turnstile | Open |
| Resend domain for lifeopsapp.com (DNS) and a `support@` address | Step 7 sending warnings | Open |
| Confirm which accounts get `never_delete` | Step 7 first live run | Done (test@example.com only) |
| Review the Learn prompt fixes from eval rounds 1–3 (listed in #66) | Learn leaving Beta | Open |
| Hand-label 10 Learn transcripts to calibrate the judge (§8.2 Process 5); optionally review the key-idea lists (findings §8) | Step 4 scores stop being provisional | Open |
| `VITE_SUPPORT_EMAIL` | Contact the founder link | Done (yichi@lifeopsapp.com) |
| Learn prompt and level rules | Step 4 | Done (#56) |
