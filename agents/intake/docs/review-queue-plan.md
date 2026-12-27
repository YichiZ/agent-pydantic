# Review queue: build plan

**Changed since:** the routes are always there, and `release` and `reopen` also need `seen`; see
[staff-app-plan.md](staff-app-plan.md).

Builds [review-queue-design.md](review-queue-design.md). Two parts that touch different files: the server in `agents/intake/`, the page
in `web/intake/`. The contract below is fixed; everything else is the builder's choice.

## Rules for both

- Tests first. No new Python dependency; the page adds only `@supabase/supabase-js`.
- The public page and its bundle don't change. The queue never calls a model and never writes to `intake_public.jobs`.
- Never log or return a token, an email address, a file path or `visitor`. Secrets come from the environment.
- `store.py`, `test_store.py`, `test_budget.py`, `test_app.py`, `hosted/README.md` and `temporal-chat-design.md` hold an unrelated uncommitted
  change (the 100-run limit): keep it. Don't commit.

## Contract

Every route needs `Authorization: Bearer <access token>`. Errors are `{"error": "<text that can be shown>"}`.

| Route | Body | 200 answer |
|---|---|---|
| `GET /api/queue` | | `{"me": Person, "tasks": [Task]}` in display order |
| `GET /api/queue/{job_id}` | | `{"task": Task, "job": JobDetail, "history": [Review]}`; also counts as activity by the holder |
| `GET /api/queue/{job_id}/pages/{n}.png` | | the page image, `Cache-Control: private, no-store` |
| `POST /api/queue/{job_id}/take` | `{"run": started_at, "asked": taken_at of the question to the office on screen, or null}` | `{"task": Task}` |
| `POST /api/queue/{job_id}/release` | `{"run": started_at}` | `{"task": Task}` |
| `POST /api/queue/{job_id}/decide` | `{"run": started_at, "decision": Decision, "note": str, "agent": AgentAnswer, "agent_wrong": [Mistake], "follow_up_on": "YYYY-MM-DD" or null}` | `{"task": Task}` |
| `POST /api/queue/{job_id}/reopen` | `{"run": started_at}` | `{"task": Task}`; back to To do |

```ts
type Person = { id: string; name: string }
type Decision = 'approved' | 'ask_office' | 'rejected'
type AgentAnswer = 'right' | 'wrong' | 'unsure'
type Mistake = 'patient' | 'exam' | 'insurance' | 'documents' | 'urgency' | 'not_needed' | 'other'
type Review = { by: Person; taken_at: string; decision: Decision | null; note: string | null
                follow_up_on: string | null; agent: AgentAnswer | null; agent_wrong: Mistake[] | null
                decided_at: string | null; closed_at: string | null
                closed_why: 'released' | 'timed_out' | 'reopened' | 'rerun' | 'followed_up' | null }
type Task = { id: string; event_id: string; run: string; title: string | null; action: string | null
              source: 'fax' | 'email'; received_at: string; maybe_urgent: boolean
              state: 'todo' | 'taken' | 'waiting' | 'done'
              review: Review | null }  // the open or decided one; under 'todo' a question whose date has come
```

| Status | When |
|---|---|
| 401 | No token, or Supabase refuses it. The page signs out and shows the sign-in form |
| 403 | "This account has no access to the review queue." |
| 404 | Not in the queue |
| 409 | Someone else holds it, it is decided, `run` isn't the current one, the caller doesn't hold it, or the office was asked since. The text says which and names the person; the page reloads the task |
| 422 | Empty note, or one over 1000 characters; no answer about the agent, or "wrong" without saying what; a follow-up date that is missing, out of range or not needed |
| 503 | Supabase or the database can't be reached. The page keeps what is on screen, the note included |

## Server

- `hosted/staff.py`: `Staff` check. Asks `GET {SUPABASE_URL}/auth/v1/user` with the caller's token on each request, then the `staff` table. Fails
  closed. No caching.
- `hosted/reviews.py`: SQL for list, take, release, decide, reopen. Each change is one transaction that locks the job row. A claim idle for
  30 minutes counts as todo, and is closed as `timed_out` when someone takes it. A review whose `run_started_at` isn't the job's is closed as `rerun`.
- `hosted/queue_routes.py`: the routes. Added only if `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` are set, so today's server keeps working
  without them. CORS also allows `Authorization`.
- `store.py`: tables `staff` and `reviews`, rights in `TABLES`. The server's login may only read `staff`.
- `setup.py`: `staff add EMAIL NAME`, `staff off EMAIL`, `staff list`. Run by the owner with `SUPABASE_SECRET_KEY`. `add` creates the account without a password if there
  is none, refuses one whose email isn't confirmed, sets `app_metadata.never_delete`, reads it back, and only then writes the staff row.
- `maybe_urgent`: `\b(stat|urgent|urgently|emergency|emergent|asap)\b` in the fax's text, ignoring case.

## Page

- `queue.html` and `src/queue/`: sign in, forgot password, choose a new password, sign out; the queue; one task using the existing `Referral`.
  Built when `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` and `VITE_API_URL` are set; without them it says that the queue isn't set up.
- Page images need the token, so they are fetched and shown as object URLs, which are released afterwards.
- "Send reset email" always gives the same answer, whether or not the account exists. New passwords need 12 characters here.
- A half-written note survives an error and a refresh of the task. Leaving with an unsaved note asks first.

## Done when

The tests in the design pass, the existing ones still do, and the whole flow, reset email included, works in a browser against a local
Supabase. Then an independent review. Going live is a separate step that needs the user's OK.
