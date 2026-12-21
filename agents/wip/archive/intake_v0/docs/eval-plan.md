# Intake agent: eval plan

Measures how well the agent resolves an event to its tenant and client, and what each event costs in time and
money. Status: built (`agents/wip/archive/intake_v0/evals/`); not yet run live, so there is no baseline yet.

Differences from the plan: a trial where the agent raises is a fifth outcome, `error`, counted in accuracy's
denominator; a bad case file exits 2.

## What is scored

Each case is one raw event with a known answer `(tenant_id, client_id)`; `null` means "no tenant" (spam, wrong
number). The answer is exact, so no LLM judge is needed: scoring is a comparison.

Each trial lands in one outcome (`no client` and `error` were added later; see the README):

| Outcome | Meaning | Why it matters |
|---|---|---|
| right | tenant and client both match | |
| wrong client | right tenant, wrong client | Stays inside the tenant; someone fixes it |
| unmatched | agent said no tenant, but there is one | Goes to a person; slow, not harmful |
| **wrong tenant** | agent named a tenant, and it is the wrong one (or the event was spam) | One tenant sees another's data. The worst outcome |

Reported per run: accuracy (right / all), the count of each outcome, pass^k over `--trials k`, accuracy by case
category, and mean seconds and mean cost per event. Any **wrong tenant** makes the run exit 1.

## Dataset

`agents/wip/archive/intake_v0/evals/cases.json`, one entry per case: `source`, raw fixture path, expected `tenant_id` and
`client_id`, and a `category`:

- `known_contact`: phone or email on file
- `changed_contact`: new phone or email; the name or signature identifies the client
- `third_party`: broker, assistant or spouse speaking for the client
- `look_alike`: name close to a client at another tenant
- `no_tenant`: spam, phishing, wrong number

Update, 2026-12-08: the 15 starting cases all passed on Sonnet 5.5. Harder ones were added in rounds until 73%
passed, but a review found the failing cases expected guesses the agent is told not to make, so they were relabelled.
The set is now 5 easy cases and 22 harder ones in `fixtures/hard/`, and Sonnet 5.5 passes all 27. Scoring gained a
fifth outcome, `no client` (right tenant, client left empty), and an `error` outcome for an agent that raises. The
README's Evals section has the categories, limits and baseline.

## Runner

`uv run --env-file <main checkout>/.env python -m agents.wip.archive.intake_v0.evals [--trials k] [--case ID...] [--save]`

- `pydantic_evals` `Dataset`, one `Case` per event, `repeat=k`, `max_concurrency` 4. Same shape as
  `agents/wip/archive/collections/evals/`.
- Each case calls the agent exactly as the worker does: `agent.run_sync(prompt(...), deps=Deps(conn))`. No change
  to the agent, its prompt or its tools.
- The tools query Postgres, so the run uses the `intake_eval` database from Docker Compose, seeded from
  `fixtures/seed.json`. The run only reads it.
- Time: `time.perf_counter()` around each run. Cost: `result.usage` priced the way collections does it. If a model
  has no price, the run says "cost not measured" instead of printing 0.
- Before any model call, the runner checks every case's fixture exists and its expected ids are in the seed, so a
  bad case file fails for free.

## Results

- `agents/wip/archive/intake_v0/evals/baseline.json`, committed: model, k, accuracy, outcome counts, by category, mean
  seconds, mean cost. `--save` writes it; later runs print the change from it.
- A short "Evals" table in the intake README with the latest baseline.

## Offline tests (default suite, no model, no money)

- Scoring: each of the four outcomes from a hand-built answer; aggregation over trials and categories.
- The case file loads, every fixture exists, and every expected id is in the seed.
- The runner end to end with `FunctionModel` (the scripted model in `tests/scripted.py`): marked `services`, since it
  needs Postgres.

## Cost of a live run

One run of 15 cases is 15 agent calls of 3 to 5 seconds each on Sonnet. My estimate is under $0.50 per trial, so
about $1.50 for `--trials 3`. The first run measures the real number. I ask before each live run.

## Not in this plan

- Scoring the `evidence` text. It would need an LLM judge; add it if wrong-evidence cases turn up.
- Generating cases with a model, or using CallCenterEN or Enron. Both cost money or need relabelling.
- Evaluating ingest, the queue or retries. The pipeline tests cover those; this eval covers the agent's decision.
