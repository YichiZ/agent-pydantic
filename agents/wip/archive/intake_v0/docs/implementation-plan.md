# Intake agent: implementation plan

Builds the pipeline in [the README](../README.md): ingest phone webhooks and Gmail, store each raw event, resolve its
tenant with a Pydantic AI agent on Celery workers, and show progress on a status page. The README is the design;
this page is how it gets built and checked.

Status: decisions approved on 2026-12-05. Scope cut to the happy path first: get one event through the whole
pipeline end to end, then add the rest.

## Decisions (approved)

| # | Decision | Choice |
|---|---|---|
| 1 | Agent model | `anthropic:claude-sonnet-5-5`, changed with `INTAKE_MODEL` |
| 2 | Frontend | A small Vite app (vanilla TypeScript) in `web/`, polling a JSON API on the ingest server. The Vite dev server proxies `/api` |
| 3 | Gmail locally | A folder of JSON files (`GMAIL_INBOX_DIR`); "mark read" moves a file to `read/` |
| 4 | Phone webhook signature | HMAC-SHA256 of the body in header `X-Webhook-Signature`, secret `PHONE_WEBHOOK_SECRET`. An assumption, not the provider's real scheme |
| 5 | Raw storage | Folder `RAW_DIR`, file `raw/{source}/{source_id}.json` |
| 6 | Postgres and Redis locally | `agents/wip/archive/intake_v0/docker-compose.yml` |
| 7 | New dependencies | `celery[redis]`, `psycopg[binary]`; Vite in `web/package.json`. Flower stays optional |
| 8 | Login | None |
| 9 | New pytest marker | `services`: tests that need Redis and Postgres, left out of the default run |

## Files

```
agents/wip/archive/intake_v0/
  README.md             design, setup, run, test
  docs/implementation-plan.md
  __init__.py           exposes the Celery app (celery -A agents.wip.archive.intake_v0)
  celery_app.py         Celery config: reliability settings, Beat schedule
  db.py                 schema, seed, claim statement, status-page queries
  ingest.py             webhook + JSON API (python -m agents.wip.archive.intake_v0.ingest)
  web/                  Vite status page
  tasks.py              poll_gmail, resolve_tenant, job tracking (sweep comes in Phase 2)
  agent.py              Pydantic AI agent, tools, output validator
  docker-compose.yml    Redis + Postgres
  fixtures/             synthetic tenants, clients, phone events, Gmail mail
  tests/                unit, services (pipeline end-to-end), e2e (live model)
```

## Phase 1: happy path (now)

| # | Task | Done when |
|---|---|---|
| 1 | Docker Compose, schema, seed | Schema matches the README data model; seed loads fixtures |
| 2 | Ingest: signed webhook → raw file → `events` row → enqueue | A signed fixture webhook gives one file and one `new` row |
| 3 | Agent: tools, `TenantMatch`, output validator | With a scripted model, the right tenant on a changed-phone event |
| 4 | `resolve_tenant`: claim, run agent, write result | Row ends `done` with the right tenant |
| 5 | `poll_gmail` on Beat | Fixture mail stored, moved to `read/`, resolved |
| 6 | JSON API + Vite page | Counts and events table update while events flow; `npm run build` passes |
| 7 | One `services` pipeline test | Real Redis, Postgres, ingest server and worker; scripted model; webhook and Gmail events end `done` with the right tenant |
| 8 | README: "Run the happy path by hand" | Exact commands, and what you see at each step |

Kept because each is a line or two: Celery reliability settings, the conditional claim `UPDATE`, `ON CONFLICT DO
NOTHING`, the signature check.

## Phase 2: failure paths (after the happy path works)

`sweep`, `on_failure` → `failed`, and tests for: duplicate webhook, bad signature, spam → `unmatched`, a task that
always fails. A live `e2e` test with the real model, run only with your OK.

## Verification before commit

1. `uv run pytest`: the whole default suite, offline, still passes
2. `docker compose -f agents/wip/archive/intake_v0/docker-compose.yml up -d`, then `uv run pytest -m services agents/wip/archive/intake_v0`
3. Run the happy path by hand from the README and watch it on the Vite page
4. Code review

## Not in this plan

- The eval dataset and eval runner (README, Evals). Next plan, after this one is merged. Generating the dataset and
  running evals both cost money.
- Real Gmail API, the phone provider's real signing scheme, S3, deployment.
- Retry or assign actions on the status page, and a login.
