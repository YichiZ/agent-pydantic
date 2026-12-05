# Processing agent

Ingests client events from two sources, stores every raw event without loss, and uses a
[Pydantic AI](https://pydantic.dev/docs/ai/overview/) agent to work out which tenant each event belongs to.
Celery workers on a Redis queue run the agent, so throughput scales by adding workers.

## Status

The happy path is built and tested end to end; the failure paths are designed below but not built yet.

- Built: ingest (signed phone webhook, `GET /api/events`), `poll_gmail` on a local stand-in inbox, `resolve_tenant` on
  Celery workers (claim, agent, result), the agent with its two lookup tools and output validator, the schema, seed
  data and synthetic fixtures, and a status page in `web/` (Vite, vanilla TypeScript).
- Verified: `uv run pytest -m services agents/processing` runs the whole pipeline on real Redis and Postgres, a real
  HTTP server and a real Celery worker, with the model scripted (no LLM): a signed phone webhook, and two mails through
  `poll_gmail`, each end `done` with the right tenant, read back through `/api/events`. Offline tests cover the
  signature check, the raw key, the agent on every fixture and the output validator. The live test
  (`-m e2e`) is written but has not been run.
- Not built yet (designed below): `sweep`, retries with backoff and `on_failure` marking `failed`, auth on the status
  page, and tests for duplicates, bad signatures and spam. Until `sweep` exists, an event whose task crashes stays
  `working`, and one whose enqueue fails after the row is written stays `new`. The `jobs` table shows which case
  it is.

Differences from the design below, and why:

- `tenants` and `clients` have a `name` column: `find_clients_by_name` needs one.
- `raw_path` holds the key relative to `RAW_DIR` (`phone/call_7f3a01.json`), so moving the folder or switching to S3
  does not rewrite rows.
- The status page is a small Vite app over a JSON API (`/api/events`) instead of server-rendered HTML, and it has
  no auth yet.

## Setup

Needs [uv](https://docs.astral.sh/uv/), Python 3.13, Docker, and Node 20+ for the status page.

```bash
docker compose -f agents/processing/docker-compose.yml up -d --wait   # Redis :6379, Postgres :5432
uv run python -m agents.processing.db                                 # tables + seed tenants and clients
(cd agents/processing/web && npm install)
```

Settings, all from the environment: `DATABASE_URL` (default the compose Postgres), `REDIS_URL` (default
`redis://localhost:6379/0`), `RAW_DIR` (default `raw/`), `GMAIL_INBOX_DIR` (default `gmail_inbox/`),
`PHONE_WEBHOOK_SECRET` (required; without it every webhook is rejected), `PROCESSING_MODEL` (default
`anthropic:claude-sonnet-5-5`), `HOST`/`PORT` for ingest (default `127.0.0.1:8000`).

## Test

```bash
uv run pytest agents/processing                     # offline: no services, no model
uv run pytest -m services agents/processing         # the pipeline on the compose Redis and Postgres; scripted model
uv run --env-file .env pytest -m e2e agents/processing   # live model on two fixture events (costs money)
```

The `services` test uses Redis database 15 and a Postgres database `processing_test`, and wipes both before and
after, so it does not touch dev data.

## Run the happy path by hand

The worker calls the real model, so this needs `ANTHROPIC_API_KEY` (in `.env`) and costs a few cents per event.
Each command in its own terminal, from the repo root, after Setup:

```bash
# 1. Worker: prints "celery@... ready." and lists the tasks poll_gmail and resolve_tenant.
uv run --env-file .env celery -A agents.processing worker --concurrency=2 -l info  # in a worktree: --env-file <main checkout>/.env

# 2. Ingest: logs "ingest on http://127.0.0.1:8000".
PHONE_WEBHOOK_SECRET=dev-secret uv run python -m agents.processing.ingest

# 3. Status page: open the URL Vite prints (http://localhost:5173). Empty table, all counts 0.
cd agents/processing/web && npm run dev

# 4. Send a signed fixture call.
F=agents/processing/fixtures/phone/call_new_phone.json
SIG=$(openssl dgst -sha256 -hmac dev-secret -hex < $F | awk '{print $NF}')
curl -X POST localhost:8000/webhooks/phone -H "X-Webhook-Signature: $SIG" --data-binary @$F
```

What you should see:

1. curl prints `{"event_id": 1, "duplicate": false}`. The raw file is at `raw/phone/call_7f3a02.json`.
2. The worker logs `Task agents.processing.tasks.resolve_tenant[...] received`, then `succeeded` a few seconds later.
3. Within 2 seconds the page shows the event: `new` or `working`, then `done` with tenant `t_cedar`, client
   `c_2001`, and the agent's evidence (the caller gave her name from a phone number nobody knew). Click the row for
   the full row and the raw event.
4. Sending the same curl again prints `"duplicate": true`; the page still has one row.

The same through Gmail: copy `agents/processing/fixtures/gmail/*.json` into `gmail_inbox/`, then run the poll once
with `uv run python -c "from agents.processing.tasks import poll_gmail; poll_gmail.delay()"` (or start
`celery -A agents.processing beat` and wait up to 5 minutes). The files move to `gmail_inbox/read/` and two `gmail`
events appear and resolve.

If the worker has no `ANTHROPIC_API_KEY`, each task fails and its row stays `working`: `on_failure` (marking it
`failed`) is not built yet. The worker log shows the error.

### Screenshots

From a run on 2026-12-05: the three phone fixtures sent as signed webhooks and the two Gmail fixtures polled, on a
worker with the scripted model (no LLM) slowed to 1.5 seconds a step so the page shows each stage.

| | |
|---|---|
| Before any event | ![Empty status page](docs/screenshots/1-empty.jpg) |
| Calls arriving: one `done`, one `working`, one `new` | ![Events in progress](docs/screenshots/2-in-progress.jpg) |
| Calls resolved, spam `unmatched`, mail arriving | ![Events resolving](docs/screenshots/3-resolving.jpg) |
| All five finished; the changed-phone call opened, with the evidence and raw event | ![Events done, one opened](docs/screenshots/4-done-with-detail.jpg) |

## Problem

Two sources of raw events:

- **Gmail**: pull. A REST API returns unread emails as a JSON array. Polling every 5 minutes is enough; up to 2 hours
  of delay is acceptable.
- **Phone**: push. The phone provider delivers call and transcript events by webhook.

Load: up to 10,000 events a day, about 2,000 an hour at peak, mostly 9am to 5pm.

Requirements:

1. **Phase 1.** Store every raw event. Never lose one.
2. **Phase 2.** Query events by tenant. Phone numbers and emails change as a client moves through stages, so a
   lookup on the sender alone is not enough. The content has to be read to find the client.

## Architecture

```
Phone ─webhook─▶ ingest API ─┐
                             ├─▶ 1. write raw JSON to raw/{source}/{source_id}.json
Gmail API ◀── Celery Beat ───┘   2. INSERT events row (status='new')
   (poll_gmail every 5 min)      3. resolve_tenant.delay(event_id) ──▶ Redis (broker)
                                                                          │
                                         ┌─ Celery worker 1 ─┐            │
                                         ├─ Celery worker 2 ─┼◀───────────┘
                                         └─ Celery worker N ─┘
                                                  │ resolve_tenant(event_id)
                                                  ▼
                                   Pydantic AI agent ── tools ──▶ Postgres (tenants, clients)
                                                  │
                                                  ▼
                                   UPDATE events SET tenant_id, status
```

This is a **work queue** (competing consumers): each task goes to exactly one worker. Pub/sub is not needed while
there is one kind of consumer. If a second consumer appears (summaries, alerts), publish `event.ingested` once and
give each consumer its own queue; ingest does not change.

### Two stages, on purpose

1. **Ingest** is cheap and is the only place an event can be lost. It writes the raw event and the `events` row
   **before** it returns 2xx or enqueues anything. If either write fails it returns a non-2xx code, so the phone provider retries
   the webhook and the next Gmail poll fetches the mail again.
2. **Tenant resolution** is slow and costs tokens. It runs on workers at whatever pace the workers and the LLM rate
   limit allow.

Postgres is the source of truth. Redis only carries `event_id`s. The `sweep` task re-enqueues any event left `new`,
or `working` past a timeout, so a crash between the `INSERT` and `.delay()`, or a message Redis lost, delays an event
but does not lose it.

### Raw storage

Raw events are files under `RAW_DIR` (default `raw/`), one per event, at `raw/{source}/{source_id}.json`. The key
is fixed per event, so a retried webhook overwrites the same file instead of adding a second one. The `raw_path`
column holds this path. Swapping the folder for S3 when deployed changes only the write and read of that one file.

## Components

| Component | What it does | Runs as |
|---|---|---|
| `ingest` | HTTP endpoint for the phone webhook. Checks the signature, writes the raw file + `events`, then enqueues. Returns 2xx only after both writes. | Web service, 1–2 replicas, public URL |
| `poll_gmail` | Celery periodic task. Fetches unread mail, same write path as the webhook, then marks each stored mail read. Retries with backoff (2s, 4s, 8s). | Scheduled by Celery Beat |
| `sweep` | Celery periodic task, every 10 minutes. Re-enqueues events stuck in `new`, or in `working` past the timeout. | Scheduled by Celery Beat |
| `resolve_tenant(event_id)` | Celery task. Claims the row, loads the raw event, runs the agent, writes `tenant_id` and `status`. | Celery workers, N replicas |
| Agent | Pydantic AI agent. Reads the event, calls lookup tools, returns a structured match. | Inside the task |
| Status page | `GET /api/events` on the ingest service, shown by the Vite app in `web/`. Each event's progress, read from Postgres. Auth not built yet. | Part of ingest, plus static files |
| Flower | Celery's dashboard for queue length and worker health | 1 replica, internal only, behind auth |
| Redis | Celery broker | Managed service |
| Postgres | `tenants`, `clients`, `events` | Managed service |
| Raw storage | Raw event JSON, one file per event | A folder; S3 when deployed |

## Data model

```
tenants  (id, telephone)
clients  (id, tenant_id, telephone, email)
events   (id, source, source_id, raw_path, tenant_id NULL, client_id NULL, evidence NULL,
          status, attempts, error NULL, trace_id NULL, created_at, started_at NULL, finished_at NULL)
         UNIQUE (source, source_id)
         INDEX (tenant_id)            -- Phase 2 queries
         INDEX (status, created_at)   -- status page and sweep
         status: new | working | done | unmatched | failed
jobs     (id, task_id, attempt, name, event_id NULL, status, error NULL,
          enqueued_at NULL, started_at NULL, finished_at NULL)
         UNIQUE (task_id, attempt)
         INDEX (event_id)              -- an event's jobs
         INDEX (status, enqueued_at)   -- jobs stuck in queued or running
         status: queued | running | succeeded | failed
```

`events.status` is the business state: was the tenant found. `jobs` is the record of what ran: one row per attempt
of any Celery task, tied to an event or not (`poll_gmail` has no `event_id`). A new kind of job gets a row with no
extra code.

How a row is written:

- **Enqueue** (`tasks.enqueue`): makes the task id, writes the row as `queued` with `enqueued_at`, then sends the
  task. The row exists before any worker can start it.
- **Start** (Celery's `task_prerun` signal): `running`. A retry is a new `attempt` with the same `task_id`; a task
  Beat started gets its first row here, with no `enqueued_at`.
- **End** (`task_postrun`): `succeeded`, or `failed` with the error.

After a breakdown:

| What you see | Meaning |
|---|---|
| An event with no job | Stored but never queued |
| A job `queued` with an old `enqueued_at` | The message was lost in Redis, or no worker is running |
| A job `running` with an old `started_at` | Its worker died mid-run; search the worker log for its `task_id` |
| No recent `poll_gmail` job | Beat is not running |

`GET /api/events/{id}` returns the event's jobs, so clicking a row on the status page shows them.

`UNIQUE (source, source_id)` makes ingest idempotent: webhook retries and Gmail returning the same unread mail
again insert nothing new.

Phase 2 queries read only Postgres: `SELECT * FROM events WHERE tenant_id = ?`. No rescan of the raw files.

## The agent

- Input: the raw event (email or call transcript).
- Tools (read only): `find_clients(phone=None, email=None)`, `find_clients_by_name(name)`.
- Output: `TenantMatch(tenant_id: str | None, client_id: str | None, evidence: str)`.
- When nothing matches with confidence, it returns `tenant_id=None` and the event is marked `unmatched` for a
  person to review. It does not guess.
- An output validator checks the answer against Postgres: the tenant exists, and a returned client belongs to that
  tenant. If not, the agent is told why and tries again.
- Called with `agent.run_sync(...)`, since Celery tasks are synchronous. This is safe with Celery's default prefork
  pool; do not switch workers to the gevent or eventlet pools.

## Frontend

A status page to watch each event, including each call analysis, move through the pipeline.

**What it shows.** One row per event, newest first:

| Column | From |
|---|---|
| Source and received time | `source`, `created_at` |
| Status | `status`: new → working → done / unmatched / failed |
| Tenant and client | `tenant_id`, `client_id` |
| Why | `evidence` from the agent, or `error` on failure |
| Attempts and duration | `attempts`, `finished_at - started_at` |
| Links | Raw event file, the agent's Logfire trace (`trace_id`) |

Above the table: a count per status, so a backlog of `new` or a pile of `failed` shows at a glance. Filters by
status, source and tenant. `unmatched` rows are the review queue for a person.

**How progress gets there.** The worker writes it to the `events` row as it goes:

1. Task starts by claiming the row in one statement:
   `UPDATE events SET status='working', started_at=now(), attempts=attempts+1 WHERE id=%s AND (status='new' OR
   (status='working' AND started_at < now() - timeout)) RETURNING ...`. No row back means another worker has it or
   it is finished, and the task exits. This stops a re-enqueued event from running twice.
2. Agent run starts: `trace_id` from Logfire
3. Task ends: `tenant_id`, `client_id`, `evidence`, `status='done'` or `'unmatched'`, `finished_at`
4. Last retry fails: the task's `on_failure` handler sets `status='failed'` and `error`. Celery does not do this
   on its own.

The page only reads Postgres. It never asks Celery or Redis, so it shows the same truth the Phase 2 queries use.

**How it's built.** Two JSON routes on the ingest service, and a small Vite app (`web/`, vanilla TypeScript):

- `GET /api/events`: the newest 200 events and a count per status
- `GET /api/events/{id}`: one event, with the raw content and the agent's evidence

The page polls `/api/events` every 2 seconds; the Vite dev server proxies `/api` to ingest, so there is no CORS.
No React, no WebSocket: one status change per event every few seconds does not need a push channel. Filters are
not built yet.

Detail on the agent's steps (each tool call and model response) lives in Logfire; the page links to the trace instead
of copying it.

**Worker health** (queue length, which worker runs what, task failure rates) comes from **Flower**, Celery's own
dashboard: `celery -A agents.processing flower`. The status page is about events; Flower is about workers.

Add later, if needed: live step-by-step progress inside one agent run (stream tool calls to the page), and actions
on the page (retry a failed event, assign a tenant to an unmatched one).

## Reliability

Celery defaults favour speed over safety. Settings this design needs:

| Setting | Why |
|---|---|
| `task_acks_late = True` | Ack after the task finishes, so a crash means a rerun, not a loss |
| `task_reject_on_worker_lost = True` | Requeue when a worker process dies mid-task |
| `broker_transport_options = {"visibility_timeout": 3600}` | Longer than the slowest agent run, or Redis hands the task to a second worker |
| `autoretry_for=(...)`, `retry_backoff=True`, `max_retries=3` | Retry LLM and network errors; after the last retry, `on_failure` sets `status='failed'` |
| `worker_prefetch_multiplier = 1` | Each worker takes one long task at a time instead of hoarding a batch |
| One Beat process | Two Beat processes poll Gmail twice |

Because a task can run more than once, `resolve_tenant` claims its row first (see "How progress gets there") and
only sets `tenant_id` on it, which is safe to repeat.

If a whole worker machine dies, Redis hands its unacked tasks to another worker only after the visibility timeout,
one hour. That fits inside the 2-hour delay allowed. `sweep` covers the same case from the Postgres side.

## Security

- **Webhook**: ingest checks an HMAC-SHA256 signature of the body with a shared secret (`PHONE_WEBHOOK_SECRET`) and
  rejects anything unsigned or wrong before writing. Match this to the phone provider's actual signing scheme when wiring the real
  service.
- **Status page and Flower** show client data. Both sit behind auth: basic auth from `STATUS_USER` and
  `STATUS_PASSWORD` at least, SSO in front when deployed. Flower is never on the public internet.

## Scaling

- Workers keep no state on their own disk. Any worker on any machine can take any task, given network access to
  Redis, Postgres, raw storage and the LLM API.
- Scale by adding worker replicas. Total in-flight tasks = replicas × `--concurrency`.
- The real limit is the LLM rate limit, not the queue. Cap concurrency there, or set a Celery `rate_limit` on
  `resolve_tenant`.
- Size it from measured run time: concurrency ≈ events per second × seconds per agent run × 2 for bursts. At 2,000
  events an hour (0.56 a second) and about 10 seconds a run, that is about 12 in flight, for example 3 replicas with
  `--concurrency=4`.
- On Kubernetes, KEDA's Redis scaler can autoscale workers on queue length.

## Where it runs

Locally, four processes, plus Flower if wanted (the exact commands are under "Run the happy path by hand"):

```bash
docker compose -f agents/processing/docker-compose.yml up -d
celery -A agents.processing worker --concurrency=4
celery -A agents.processing beat
python -m agents.processing.ingest      # also serves /api/events for the status page in web/
celery -A agents.processing flower      # optional: worker dashboard
```

Locally, raw storage is a `raw/` folder, Postgres runs in Docker, and Gmail and phone calls are JSON fixture files.

Deployed (Railway, Render, ECS or Kubernetes), it is one Docker image run as several services:

| Service | Command | Replicas |
|---|---|---|
| ingest (and status page) | `python -m agents.processing.ingest` | 1–2 |
| flower | `celery flower` | 1, internal only |
| beat | `celery beat` | exactly 1 |
| worker | `celery worker` | N |
| Redis | managed | 1 |

## Evals

### Dataset

No public dataset labels events by tenant when a client's contact details change, so the eval set is synthetic.
Public transcripts and emails serve only as style references for realistic text.

Generation:

1. Seed Postgres with about 20 tenants and 100 clients, each with a phone and email.
2. Script each client's journey across stages (intro, documents, signing, service). At chosen points the client
   changes contact details: a new phone, a personal email instead of a work one, or a broker writing on their behalf.
3. Have an LLM write each event (an email or a call transcript) from the script, using the style references below.
4. The labels come from the script: the correct `tenant_id` for every event, or `None`.
5. Spot-check about 10% of events against their labels. Generated text can leak the answer, for example by naming
   the tenant outright.

Hard cases, about 30% of the set:

- Unknown phone number, but the caller names the business or a policy number
- New email address, same name and company
- A broker or assistant speaking for the client
- Two clients with similar names at different tenants
- A shared phone line, such as a business front desk
- Spam or wrong-number events, where the right answer is no tenant

Start with 50 to 100 labeled events.

Style references (not labels; names and numbers are redacted or unrelated):

| Source | What it is | Use | License |
|---|---|---|---|
| CallCenterEN (AIxBlock, Hugging Face; [paper](https://arxiv.org/abs/2507.02958)) | About 91,700 PII-redacted call-center transcripts, text only, including about 1,750 auto insurance and 1,790 auto and health insurance inbound calls | What real insurance calls sound like | CC BY-NC 4.0, gated. Non-commercial only. |
| Enron email corpus ([CMU](https://www.cs.cmu.edu/~enron/)) | About 500,000 real corporate emails, 1999 to 2002 | Email mess: threads, forwards, signatures, one person writing from several addresses | Released for research. Do not republish individual messages. |

Check each dataset's page for exact folder names, counts and terms before use. Keep downloaded copies out of git.

### Running

- Run through `pydantic_evals`. Per trial, record accuracy (right tenant, right `None`), time and cost, as the
  browser evals do.
- Inspect traces in Logfire: which tools were called, and why a wrong match was chosen.

## Not in scope yet

- **Pub/sub topic**: add when a second kind of consumer needs the same events.
- **Vector search over events**: exact lookups plus the model reading the content come first.
- **Temporal or another workflow engine**: the job is one step; a task queue is enough.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Postgres `SKIP LOCKED` / Procrastinate | No broker to run, but retries and scheduling are hand-written or less familiar |
| arq | Async like Pydantic AI and smaller, but less widely known |
| RQ, Dramatiq, Huey | Simpler, fewer built-in features (scheduling, routing, monitoring) |
| SQS | Fine broker for Celery on AWS; Redis is simpler to run locally |
