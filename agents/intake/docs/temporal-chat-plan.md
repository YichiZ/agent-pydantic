# Tracked runs, chat and public hosting: build plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan
> task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A public page where a visitor can run a sample referral as a tracked Temporal workflow and ask a read-only chat
about any referral.

**Architecture:** One FastAPI app on Cloud Run serves runs and chat. Cloud Tasks calls it once per run; that request
starts the workflow and runs a worker for it until it ends. Published results stay plain files on Amplify.

**Tech Stack:** Python 3.13, FastAPI, temporalio, Pydantic AI, psycopg, Google Cloud Run / Tasks / Healthcare API,
React and Vite.

**Spec:** [temporal-chat-design.md](temporal-chat-design.md)

## Global constraints

- The intake agent's prompt, tools, rules and READY check do not change.
- Temporal sees only job ids, step names and error types. Never an exception's message, a page, a name or a date of birth.
- OpenAI: $5 a UTC day for everyone together; per visitor and day 5 runs and 30 questions. Model `openai:gpt-6.1-terra`
  when hosted, `openai-codex:gpt-6.1-terra` locally.
- Only the events committed in `agents/intake/events/` can be run. No uploads.
- Database errors and URLs never reach a response or a log. Reuse `jobs.Unavailable`.
- `python -m agents.intake run`, `serve` and `export` keep working as they do now, and evals don't need Temporal.
- New dependency allowed: `temporalio>=1.30,<2`. No other without a stated reason.
- Offline tests need no network, key or cloud. Live runs in development use the Codex login.
- Synthetic data only. No secret in the repo, the image or output.
- Ruff clean, lines up to 120, functions under 50 lines, files under 400.

## Review focus

1. The process is killed after the agent's result is saved and before `finish`: the job completes and no model is called.
2. Cloud Tasks delivers the same job twice at the same time: one workflow, one result, both requests end with 200.
3. Two visitors ask when $0.01 is left of the day's $5: at most the reservations that fit are accepted.
4. A chat answer quotes a page of a referral that no tool returned in this turn: rejected.
5. The visitor reloads or closes the page during a run: the run finishes, and its address shows the result.

## Files

```
agents/intake/hosted/store.py        intake_public tables: jobs, steps, chats, usage and its limits
agents/intake/hosted/workflow.py     ReferralWorkflow only (imported by Temporal's sandbox)
agents/intake/hosted/activities.py   read, agent, finish, fail
agents/intake/hosted/run.py          start or join a workflow and run a worker until it ends
agents/intake/hosted/app.py          the public API
agents/intake/hosted/setup.py        create the schema and login, publish the 42 results (run by hand)
agents/intake/hosted/Dockerfile, README.md
agents/intake/chat.py                the chat agent, its tools and its answer check
web/intake/src/Run.tsx, Chat.tsx     steps of a run; chat pane
```

---

### Task 1: Patient records on Google

In progress separately: `providers/google_fhir/` and `agents/intake/medplum.py`.
Produces `Medplum.from_env()`, which uses `GOOGLE_FHIR_STORE` when it is set.

---

### Task 2: Tables and limits

**Files:** create `hosted/store.py`; test `tests/test_store.py` (uses the existing `database` fixture's server).

**Produces:**

```python
class LimitReached(Exception): ...          # its message is safe to show the visitor
def init(conn) -> None
def publish(conn, job: dict) -> UUID        # insert or replace a published result, by event_id
def create_run(conn, event_id: str, pdf_path: str, pdf_sha256: str, visitor: str) -> UUID   # counts the run
def begin_step(conn, job_id, step: str) -> dict | None      # saved output if done, else marks it started
def end_step(conn, job_id, step: str, output: dict, cost_usd: float | None = None) -> None
def set_event(conn, job_id, event: Event) -> None
def finish(conn, job_id, output: dict) -> bool              # only from pending or in_progress
def fail(conn, job_id, message: str) -> bool                # the same
def get_run(conn, job_id) -> dict | None                    # job plus steps in order
def find(conn, text: str, decision: str | None) -> tuple[int, list[dict]]   # published only, at most 100
def reserve(conn, visitor: str, kind: Literal['run', 'chat'], usd: float) -> int    # raises LimitReached
def settle(conn, usage_id: int, usd: float) -> None
def delete_old(conn, days: int = 30) -> None                # visitors' runs and chats, never published ones
```

- [ ] Write tests: published event ids are unique and visitors' runs of the same event are not; `finish` after `fail`
  changes nothing and returns False; `begin_step` twice raises `attempts` to 2; `end_step` then `begin_step` returns the
  output; `delete_old` keeps published rows.
- [ ] Write tests for limits: 20 threads reserving $0.45 at once leave a day's total of at most $5; the 6th run and 31st
  question of a visitor are refused, another visitor's are not; retries of a run's agent step reserve money without
  counting as another run; an unsettled reservation counts in full; yesterday's rows don't count.
- [ ] Write a test that a login with only the grants in `init` can use these functions and gets "permission denied" on
  `healthcare_intake.jobs` and on a table in another schema.
- [ ] Implement. One advisory lock per day around check and insert in `reserve`. Row level security on every table, with
  one policy for `intake_public_app`. `init` takes the role as given; it never holds a password.
- [ ] Tests pass, ruff clean, commit.

---

### Task 3: The workflow

**Files:** create `hosted/workflow.py`, `activities.py`, `run.py`; tests `tests/test_workflow.py`,
`tests/crash_drill.py`; modify `pyproject.toml`, `agents/intake/agent.py` only to accept a request timeout and usage
limits as optional arguments of `run_event`.

**Consumes:** Task 2. **Produces:**

```python
STEPS = ('read', 'agent', 'finish')
@workflow.defn class ReferralWorkflow: async def run(self, job_id: str) -> None
class Activities: def __init__(self, connect, ehr, model)    # methods read, agent, finish, fail, each (job_id: str) -> None
async def work(client: Client, activities: Activities, job_id: str) -> None   # returns when the workflow has ended
RUN_RESERVE_USD: float                                        # worked out from the limits below
```

| Activity | start_to_close | heartbeat | attempts |
|---|---|---|---|
| read | 180 s | 30 s, sent every 10 s | 3 |
| agent | 240 s | 30 s, sent every 10 s | 2 |
| finish, fail | 15 s | | 5 |

Workflow timeout 12 min, id `referral-<job_id>`, task queue `referral-<job_id>`, reuse policy REJECT_DUPLICATE.
OpenAI client: 120 s a request, `max_retries=0`. At most 8 model requests and 4,000 output tokens each.

- [ ] Write tests with Temporal's test server and `FunctionModel`: normal run with steps in order; each activity failing
  once then working; agent failing twice gives a failed job with a safe message; `work` twice at once, and again after the
  end, gives one workflow; a saved agent output means the model isn't called; a job without READY support behaves as in
  the terminal.
- [ ] Write a test that puts a marker name, date of birth and sentence in the event, in the model's answer and in each
  exception's message, then searches the whole exported history (payloads decoded, failures and stack traces included) and
  finds none.
- [ ] Write a replay test against a history saved in `tests/`.
- [ ] Write a test that the most expensive run the limits allow, over all 42 faxes, costs at most `RUN_RESERVE_USD`.
- [ ] Implement. Activities are synchronous, in a thread pool. Every exception leaving an activity is a new
  `ApplicationError(type=…)` raised `from None`, with a fixed message.
- [ ] `crash_drill.py`: starts Temporal's dev server and a worker process, kills the worker with SIGKILL during the agent
  step, runs `work` again and prints pass or fail: job completed, `read` attempts 1, `agent` attempts 2. A second case
  kills it after the agent's result is saved: the model is called once in all.
- [ ] Run the drill; tests pass, ruff clean, commit.

---

### Task 4: Chat

**Files:** create `agents/intake/chat.py`, `tests/test_chat.py`, `tests/chat_questions.json`, `tests/test_chat_e2e.py`.

**Consumes:** `store.find`, `store.get_run`, `citations.find`, the EHR client. **Produces:**

```python
class Cite(BaseModel): job_id: UUID | None; page: int | None; quote: str | None; patient_id: str | None
class Paragraph(BaseModel): text: str; cites: list[Cite] = Field(min_length=1)
class Answer(BaseModel): paragraphs: list[Paragraph]; not_found: bool = False
async def ask(question: str, history: list[ModelMessage], deps: ChatDeps, model=None) -> tuple[Answer, list[ModelMessage], float | None]
CHAT_RESERVE_USD: float
```

- [ ] Write tests for each rejection in the design, for accepting a correct answer, for `not_found`, for two failed
  corrections ending in the fixed sentence, for the visitor's open run being visible and another run not, and for a tool
  failure (the EHR down) that doesn't become a made-up answer.
- [ ] Implement with an output validator that raises `ModelRetry` naming the bad citation. The record of what the tools
  returned is new for each question.
- [ ] Write 15 questions with checkable answers (referrals that must and must not be named, facts that must appear),
  covering every kind in the design. The live test records right or wrong, seconds and list price for each.
- [ ] Tests pass, ruff clean, commit. Run the 15 live on the Codex login; fix the chat's own prompt if needed.

---

### Task 5: The public API

**Files:** create `hosted/app.py`, `hosted/setup.py`, `hosted/Dockerfile`, `hosted/README.md`; test `tests/test_app.py`.

| Route | Body | Answer |
|---|---|---|
| `POST /api/runs` | `{event_id}` | 202 `{id}`; 404 unknown sample; 429 with the limit's message; 503 paused |
| `GET /api/runs/{id}` | | the viewer's `JobDetail` plus `steps: [{step, status, seconds}]`; 404 |
| `POST /api/chat` | `{chat_id?, question, run_id?}` | `{chat_id, answer}` with boxes for each quote; 422 too long; 429; 503 |
| `POST /internal/work` | `{job_id}` with header `x-intake-secret` | 200 when the workflow has ended; 403 |
| `GET /health` | | 200 |

- [ ] Write tests for every status above, and: a wrong secret is compared in constant time and reveals nothing; the visitor
  is taken from the last address in `X-Forwarded-For`, so a forged first one doesn't change it; a job whose task can't be
  queued is marked failed; a job pending for over 5 minutes shows as failed; CORS allows only `ALLOWED_ORIGIN`; no
  response holds a database URL, a stack trace or a visitor hash.
- [ ] Implement. Reuse `server.detailed` and its error handlers. Cloud Tasks is called over REST with httpx and the
  service account's token. `delete_old` runs when a run is created.
- [ ] `setup.py`: `init`, and `publish` from the `healthcare_intake.jobs` rows of the 42 committed events.
- [ ] Dockerfile: python slim, Tesseract, `uv sync --frozen --no-dev`, a user that isn't root. Build it and run one event
  in it, to be sure Tesseract's version reads the faxes as well as the Mac's: compare the text of all 42.
- [ ] Tests pass, ruff clean, commit.

---

### Task 6: The page

**Files:** create `web/intake/src/Run.tsx`, `Chat.tsx` and their tests; modify `App.tsx`, `Referral.tsx`, `api.ts`,
`index.css`, `labels.ts`.

- [ ] Write tests: without `VITE_API_URL` neither the run button nor the chat shows, so `serve` and the current site look
  the same; steps appear as the API reports them and polling stops at the end; a run's address (`#run-<id>`) opens it after
  a reload; a 429's message is shown; an answer's citation opens the page and quote; `not_found` and errors are readable;
  the chat is usable by keyboard, and new answers are announced.
- [ ] Implement in the viewer's existing style, plain CSS, no new dependency. Three columns when wide; the chat becomes a
  panel that opens when narrow.
- [ ] Tests, lint and build pass. Check it in a browser at 1440, 1024 and 390 wide. Commit.

---

### Task 7: Review, measure, deploy

- [ ] Independent review of the whole branch, one round of fixes, and a security review of the public API.
- [ ] Run all 42 samples through the workflow locally on Codex and compare with the last results; run the crash drill.
- [ ] Create the restricted login and `intake_public` in Supabase; publish the 42 results.
- [ ] Secrets, service accounts, queue, image, Cloud Run service. 90-day Temporal key.
- [ ] Build the page with the API's address, export, upload to Amplify. Keep the previous site.
- [ ] On the live site: a run and a chat; the page closed during a run; a first request after a quiet period, timed; a
  request without the secret; a visitor over the limit. Look at the workflow's history in Temporal for patient details.
- [ ] Results and costs in the README and design; open PRs. No merging.
