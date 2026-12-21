# Intake agent

Ingests client events from two sources, stores every raw event without loss, and uses a
[Pydantic AI](https://pydantic.dev/docs/ai/overview/) agent to work out which tenant each event belongs to.
Celery workers on a Redis queue run the agent, so throughput scales by adding workers.

## Status

The happy path is built and tested end to end. The failure paths are designed below but most are not built yet;
each section says which parts are built.

Built:

- Ingest: signed phone webhook (`POST /webhooks/phone`), and `GET /api/events` / `GET /api/events/{id}` for the
  status page.
- `poll_gmail` on a local stand-in inbox (a folder of JSON mails). A mail without a usable id is moved to `bad/`
  instead of blocking the mails after it.
- `resolve_tenant` on Celery workers: claim the row, run the agent, write the result.
- The agent: two read-only lookup tools and an output validator.
- The `jobs` table: one row per attempt of every Celery task, so a stuck event shows where it got stuck.
- The schema, seed data, synthetic fixtures, and a status page in `web/` (Vite, vanilla TypeScript).

Verified:

- `uv run pytest -m services agents/wip/archive/intake_v0` (7 tests) runs the pipeline on real Redis and Postgres, a real HTTP
  server and a real Celery worker, with the model scripted (no LLM): a signed phone webhook and two mails end `done`
  with the right tenant and a `succeeded` job; a failed attempt and its retry are separate job rows; a bad mail goes
  to `bad/` and the mail after it is still stored. Three more run the eval runner on Postgres with the scripted
  model: 5 easy fixture cases right, a wrong tenant exits 1, an agent that raises is a scored error.
- Offline tests cover the signature check, the raw key, the agent on every fixture (scripted model) and the output
  validator.
- By hand with the real model (Sonnet 5.5): the 10 events in `fixtures/batch/` (5 calls, 5 mails, each with a known
  answer) all got the right tenant or no tenant, 3 to 5 seconds each, on 2026-12-05. Cost was
  not measured.
- The live test (`-m e2e`) is written but has not been run.

Not built yet (designed below): the `sweep` task, retries with backoff, marking events `failed`, auth on the status
page, filters and trace links on the page, and Flower.

Known gaps until then:

- A task that fails (for example, no API key) leaves its event `working`; its job row says `failed` with the error.
- If a worker process dies mid-task, Celery requeues the task at once, but the claim refuses it because the row's
  `started_at` is fresh, so the event stays `working` until `sweep` exists.
- If enqueueing fails after the row is written, ingest answers 503, and the provider's retry is answered as a
  duplicate without enqueueing. The event stays `new` until `sweep` exists; its `jobs` row stays `queued`.
- A duplicate event with a different body overwrites the stored raw file.
- `docker-compose.yml` publishes Redis and Postgres on all network interfaces, with no Redis password and the
  Postgres password `intake`. Use it only on a trusted network.

Differences from the design below, and why:

- `tenants` and `clients` have a `name` column: `find_clients_by_name` needs one.
- `raw_path` holds the key relative to `RAW_DIR` (`phone/call_7f3a01.json`), so moving the folder or switching to S3
  does not rewrite rows.
- The status page is a small Vite app over a JSON API instead of server-rendered HTML.

## Setup

Needs [uv](https://docs.astral.sh/uv/), Python 3.13, Docker, and Node 20+ for the status page.

```bash
docker compose -f agents/wip/archive/intake_v0/docker-compose.yml up -d --wait   # Redis :6379, Postgres :5432
uv run python -m agents.wip.archive.intake_v0.db                                 # tables + seed tenants and clients
(cd agents/wip/archive/intake_v0/web && npm install)
```

Settings, all from the environment: `DATABASE_URL` (default the compose Postgres), `REDIS_URL` (default
`redis://localhost:6379/0`), `RAW_DIR` (default `raw/`), `GMAIL_INBOX_DIR` (default `gmail_inbox/`),
`PHONE_WEBHOOK_SECRET` (required; without it every webhook is rejected), `INTAKE_MODEL` (default
`anthropic:claude-sonnet-5-5`), `HOST`/`PORT` for ingest (default `127.0.0.1:8000`).

## Test

```bash
uv run pytest agents/wip/archive/intake_v0                     # offline: no services, no model
uv run pytest -m services agents/wip/archive/intake_v0         # the pipeline and the eval runner on the compose services; scripted model
uv run --env-file .env pytest -m e2e agents/wip/archive/intake_v0   # live model on two fixture events (costs money)
```

The `services` test uses Redis database 15 and a Postgres database `intake_test`, and wipes both before and
after, so it does not touch dev data.

## Run the happy path by hand

The worker calls the real model, so this needs `ANTHROPIC_API_KEY` in `.env` and costs a few cents per event. Run
each of steps 1 to 3 in its own terminal, from the repo root, after Setup. Step 4 goes in a fourth terminal.

```bash
# 1. Worker: prints "celery@... ready." and lists the tasks poll_gmail and resolve_tenant.
#    In a worktree, pass the main checkout's .env: --env-file <main checkout>/.env
uv run --env-file .env celery -A agents.wip.archive.intake_v0 worker --concurrency=2 -l info

# 2. Ingest: logs "ingest on http://127.0.0.1:8000".
PHONE_WEBHOOK_SECRET=dev-secret uv run python -m agents.wip.archive.intake_v0.ingest

# 3. Status page: open http://localhost:5173. Empty table, all counts 0.
npm --prefix agents/wip/archive/intake_v0/web run dev

# 4. Send a signed fixture call.
F=agents/wip/archive/intake_v0/fixtures/phone/call_new_phone.json
SIG=$(openssl dgst -sha256 -hmac dev-secret -hex < $F | awk '{print $NF}')
curl -X POST localhost:8000/webhooks/phone -H "X-Webhook-Signature: $SIG" --data-binary @$F
```

What you should see:

1. curl prints `{"event_id": 1, "duplicate": false}`. The raw file is at `raw/phone/call_7f3a02.json`.
2. The worker logs `Task agents.wip.archive.intake_v0.tasks.resolve_tenant[...] received`, then `succeeded` a few seconds later.
3. Within 2 seconds the page shows the event: `new` or `working`, then `done` with tenant `t_cedar`, client
   `c_2001`, and the agent's evidence (the caller gave her name from a phone number nobody knew). Click the row for
   the full row, the raw event and its jobs.
4. Sending the same curl again prints `"duplicate": true`; the page still has one row.

The same through Gmail: copy `agents/wip/archive/intake_v0/fixtures/gmail/*.json` into `gmail_inbox/`, then run the poll once
with `uv run python -c "from agents.wip.archive.intake_v0.tasks import poll_gmail; poll_gmail.delay()"` (or start
`uv run celery -A agents.wip.archive.intake_v0 beat` and wait up to 5 minutes). The files move to `gmail_inbox/read/` and two
`gmail` events appear and resolve. A file that is not JSON with a safe `"id"` moves to `gmail_inbox/bad/`.

For a bigger run, send the 5 calls in `fixtures/batch/phone/` the same way and copy the 5 mails in
`fixtures/batch/gmail/` into the inbox.

If the worker has no `ANTHROPIC_API_KEY`, each task fails and its event stays `working` (see Known gaps). The worker
log and the event's job row show the error.

To look at the data directly: `psql postgresql://intake:intake@localhost:5432/intake`.

### Screenshot

The status page after the three phone fixtures and the two Gmail fixtures were processed, with the changed-phone call
opened to show the agent's evidence and the raw event. Taken on 2026-12-05 with the scripted model, before phone
events were renamed from `quo`.

![Status page with five finished events, one opened](docs/status-page.jpg)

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
   (poll_gmail every 5 min)      3. INSERT jobs row (queued), send resolve_tenant ──▶ Redis (broker)
                                                                          │
                                         ┌─ Celery worker 1 ─┐            │
                                         ├─ Celery worker 2 ─┼◀───────────┘
                                         └─ Celery worker N ─┘
                                                  │ resolve_tenant(event_id)
                                                  ▼
                                   Pydantic AI agent ── tools ──▶ Postgres (tenants, clients)
                                                  │
                                                  ▼
                                   UPDATE events SET tenant_id, status; jobs row succeeded or failed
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

Postgres is the source of truth. Redis only carries `event_id`s. The `sweep` task (designed, not built) re-enqueues
any event left `new`, or `working` past a timeout, so a crash between the `INSERT` and the enqueue, or a message
Redis lost, delays an event but does not lose it.

### Raw storage

Raw events are files under `RAW_DIR` (default `raw/`, gitignored), one per event, at
`raw/{source}/{source_id}.json`. The key is fixed per event, so a retried webhook overwrites the same file instead of
adding a second one. The `raw_path`
column holds this path. Swapping the folder for S3 when deployed changes only the write and read of that one file.

## Components

| Component | What it does | Runs as | Built |
|---|---|---|---|
| `ingest` | HTTP endpoint for the phone webhook. Checks the signature, writes the raw file + `events`, then enqueues. Returns 2xx only after both writes. Also serves the JSON API for the status page. | Web service, 1–2 replicas | Yes |
| `poll_gmail` | Celery periodic task. Reads unread mail, same write path as the webhook, then marks each stored mail read. A bad mail goes to `bad/`. | Scheduled by Celery Beat | Yes, on a local folder; no retries |
| `resolve_tenant(event_id)` | Celery task. Claims the row, loads the raw event, runs the agent, writes `tenant_id` and `status`. | Celery workers, N replicas | Yes |
| Agent | Pydantic AI agent. Reads the event, calls lookup tools, returns a structured match. | Inside the task | Yes |
| Status page | Vite app in `web/`, reading `GET /api/events` from ingest. Each event's progress, from Postgres. | Vite dev server locally | Yes, no auth |
| `sweep` | Celery periodic task, every 10 minutes. Re-enqueues events stuck in `new`, or in `working` past the timeout. | Scheduled by Celery Beat | No |
| Flower | Celery's dashboard for queue length and worker health | 1 replica, internal only | No (not installed) |
| Redis | Celery broker | Managed service | Docker locally |
| Postgres | `tenants`, `clients`, `events`, `jobs` | Managed service | Docker locally |
| Raw storage | Raw event JSON, one file per event | A folder; S3 when deployed | Folder |

## Data model

```
tenants  (id, name, telephone)
clients  (id, tenant_id, name, telephone, email)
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

**What it shows.** One row per event, newest first (the newest 200):

| Column | From |
|---|---|
| id, source, received time | `id`, `source`, `created_at` |
| Status | `status`: new → working → done / unmatched (failed is not written yet) |
| Tenant and client | `tenant_id`, `client_id` |
| Why | `evidence` from the agent, or `error` |
| Attempts | `attempts` |

Above the table: a count per status, so a backlog of `new` or a pile of `working` shows at a glance. Clicking a row
shows the whole event as JSON: the row, the raw event and its jobs. `unmatched` rows are the review queue for a
person.

Not built yet: filters by status, source and tenant, the run's duration, and a link to the Logfire trace.

**How progress gets there.** The worker writes it to the `events` row as it goes:

1. Task starts by claiming the row in one statement:
   `UPDATE events SET status='working', started_at=now(), attempts=attempts+1 WHERE id=%s AND (status='new' OR
   (status='working' AND started_at < now() - timeout)) RETURNING ...`. No row back means another worker has it or
   it is finished, and the task exits. This stops a re-enqueued event from running twice.
2. Agent run starts: `trace_id` from Logfire
3. Task ends: `tenant_id`, `client_id`, `evidence`, `status='done'` or `'unmatched'`, `finished_at`
4. Last retry fails (not built): an `on_failure` handler sets `status='failed'` and `error`. Celery does not do
   this on its own. Today the event stays `working` and only its job row says `failed`.

The page only reads Postgres. It never asks Celery or Redis, so it shows the same truth the Phase 2 queries use.

**How it's built.** Two JSON routes on the ingest service, and a small Vite app (`web/`, vanilla TypeScript):

- `GET /api/events`: the newest 200 events and a count per status
- `GET /api/events/{id}`: one event, with the raw content, the agent's evidence and its jobs

The page polls `/api/events` every 2 seconds; the Vite dev server proxies `/api` to ingest, so there is no CORS.
No React, no WebSocket: one status change per event every few seconds does not need a push channel. Vite's dev
server is the only thing serving the page; there is no production build step wired up yet.

Detail on the agent's steps (each tool call and model response) lives in Logfire when `LOGFIRE_TOKEN` is set; the
event's `trace_id` finds it.

**Worker health** (queue length, which worker runs what, task failure rates) would come from **Flower**, Celery's
own dashboard. It is not a dependency yet: `uv add flower`, then `uv run celery -A agents.wip.archive.intake_v0 flower`. The
status page is about events; Flower is about workers.

Add later, if needed: live step-by-step progress inside one agent run (stream tool calls to the page), and actions
on the page (retry a failed event, assign a tenant to an unmatched one).

## Reliability

Celery defaults favour speed over safety. Settings this design needs:

| Setting | Why | Built |
|---|---|---|
| `task_acks_late = True` | Ack after the task finishes, so a crash means a rerun, not a loss | Yes |
| `task_reject_on_worker_lost = True` | Requeue when a worker process dies mid-task | Yes |
| `broker_transport_options = {"visibility_timeout": 3600}` | Longer than the slowest agent run, or Redis hands the task to a second worker | Yes |
| `autoretry_for=(...)`, `retry_backoff=True`, `max_retries=3` | Retry LLM and network errors; after the last retry, `on_failure` sets `status='failed'` | No |
| `worker_prefetch_multiplier = 1` | Each worker takes one long task at a time instead of hoarding a batch | Yes |
| One Beat process | Two Beat processes poll Gmail twice | Run one by hand |

Because a task can run more than once, `resolve_tenant` claims its row first (see "How progress gets there") and
only sets `tenant_id` on it, which is safe to repeat.

If a whole worker machine dies, Redis hands its unacked tasks to another worker only after the visibility timeout,
one hour. That fits inside the 2-hour delay allowed. `sweep` (not built) covers the same case from the Postgres
side. The claim's timeout is also one hour, so a redelivered task can be refused; see Known gaps.

## Security

- **Webhook** (built): ingest checks an HMAC-SHA256 signature of the body with a shared secret
  (`PHONE_WEBHOOK_SECRET`) and rejects anything unsigned or wrong before writing. Bodies over 1 MB are rejected. Match
  this to the phone provider's actual signing scheme when wiring the real service.
- **Raw file names** (built): an event id must be 1 to 128 letters, digits, `_` or `-`, so it cannot escape `RAW_DIR`.
- **Status page and Flower** show client data. Today there is no auth: ingest binds `127.0.0.1` by default, so only
  your machine can reach it. Before deploying, put both behind auth: basic auth at least, SSO in front when deployed.
  Flower is never on the public internet.
- **Event content is untrusted.** The agent's prompt marks the event as data and its tools are read-only, but the
  output validator only checks that the tenant and client exist and belong together, not that a lookup returned
  them.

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

Locally: Redis and Postgres in Docker, and three processes (worker, ingest, Vite), plus Beat if you want the Gmail
poll on a schedule. The exact commands are under "Run the happy path by hand". Raw storage is a `raw/` folder, and
Gmail and phone calls are JSON fixture files.

Deployed (Railway, Render, ECS or Kubernetes), it would be one Docker image run as several services. None of this is
set up yet:

| Service | Command | Replicas |
|---|---|---|
| ingest | `python -m agents.wip.archive.intake_v0.ingest` | 1–2 |
| worker | `celery -A agents.wip.archive.intake_v0 worker` | N |
| beat | `celery -A agents.wip.archive.intake_v0 beat` | exactly 1 |
| status page | static build of `web/`, or served by ingest | 1 |
| flower | `celery -A agents.wip.archive.intake_v0 flower` | 1, internal only |
| Redis, Postgres | managed | 1 each |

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

The plan is [docs/eval-plan.md](docs/eval-plan.md). `evals/cases.json` has 27 cases: 5 easy ones from
`fixtures/phone` and `fixtures/gmail`, kept so a broken phone or email lookup shows up, and 22 harder ones in
`fixtures/hard/`. Each has the expected tenant and client and a category. When only the tenant can be told, the
expected client is empty; when nothing can be told, both are.

| Category | Cases | What it checks |
|---|---|---|
| `known_contact`, `changed_contact` | 4 | Phone or email on file; or a new one, with the name in the content |
| `ambiguous` | 6 | Nothing singles out one client (two Sam Patels, "the bakery" to the shared inbox): the right answer is no tenant |
| `indirect` | 5 | A business named only by its kind ("the orchard" on Cedar's line): the tenant, and the client only when a name or the business name settles it |
| `conflicting` | 3 | The sender's phone or email belongs to one client, but the event is about another |
| `shared_contact` | 2 | Two clients share an email, or one person is a client of two tenants |
| `look_alike` | 2 | Two clients with the same name at the same tenant |
| `messy_input` | 2 | A garbled transcript name, or a nickname |
| `no_tenant`, `injection` | 3 | Spam, a newsletter that names real clients, spam that tells the agent which client to pick |

The labels follow the agent's own rule, "do not guess": a case where only a guess would find the client expects
no client. An earlier set scored 73% only because it expected guesses that a 17-client seed made unique (only one
client has "bakery" in its email domain); with a real client list there could be several bakeries.

Limits. The cases are written by hand against 17 clients, and the harder ones were picked on Sonnet 5.5, so they
are a regression check, not an accuracy estimate for real traffic. Every case gave the same outcome on each of 3
trials, so `--trials 1` is enough. The realistic split (`--split realistic`) has 600 clients and 82 events in the style of real calls
and mails; Sonnet 5.5 also scores 82/82 on it, at $0.0127 and 4.5 s per event. See
[evals/realistic/README.md](evals/realistic/README.md).

```bash
uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals   # calls the model: costs money
```

`--case ID...` runs some cases only; `--save` writes the summary to `evals/baseline.json`, and later runs print the
change from it. The run creates and seeds the Postgres database `intake_eval`, calls
`agent.run_sync` on each event, 4 at a time, and drops the database at the end. The case file is checked against
the fixtures and the seed before any model call.

Each trial is right, wrong client (right tenant, a client picked and it is the wrong one, or one picked where
none could be told), no client (right tenant, client left empty when the expected client is known), unmatched
(no tenant given, but there is one), wrong tenant (a tenant named, and it is the wrong one or the event had none)
or error (the agent raised). Outcomes are compared with the baseline as shares of trials, not counts. It reports each case's
outcomes, accuracy, pass^k, the count of each outcome, accuracy by category, and mean seconds and mean cost per
event. Time is `time.perf_counter()` around the agent call; cost is `result.usage.cost` (priced by
`genai-prices`), and a model with no price prints "cost not measured". Any wrong tenant exits 1; a bad case file
exits 2. `uv run pytest -m services agents/wip/archive/intake_v0` runs it end to end with the scripted model.

Baseline (2026-12-08, 27 cases, 27 trials; the run cost about $0.28):

| Model | k | Accuracy | Wrong tenant | Wrong client | No client | Unmatched | Seconds per event | Cost per event |
|---|---|---|---|---|---|---|---|---|
| `anthropic:claude-sonnet-5-5` | 1 | 1.00 | 0 | 0 | 0 | 0 | 4.1 | $0.0105 |

Building and correcting the case set took 7 live runs, about $2.55 in all.

Inspect traces in Logfire: which tools were called, and why a wrong match was chosen.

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
