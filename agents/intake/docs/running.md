# Running the intake agent

Setup, commands, the viewer and every setting. For what it does, see the [README](../README.md).

## Setup

The e2e cases pin Medplum's patient ids: `tests/expected.json` names the patient each event must match, and the
events in `events/` carry those patients' names and birth dates. A reseed (`load_synthea.py` on a fresh Medplum)
makes new patients with new ids, so the cases must be rebuilt. No script does this; it is a manual step: pick new
patients from the seed and rewrite each event and its `expected.json` entry (the procedure is Task 6, steps 1 and 2,
in [iteration-1-plan.md](iteration-1-plan.md)). The offline tests do not depend on the seed.

1. Start Medplum and load the synthetic EHR data: see [providers/medplum/README.md](../../../providers/medplum/README.md).
   It adds the Medplum variables to the repo's `.env`, which the agent and the e2e tests read themselves.
2. Log in to Codex once with `codex login`. The default model, `openai-codex:gpt-6.1-terra`, runs on the Codex
   subscription, not on an API key.

3. To run PDFs, install Tesseract: `brew install tesseract`.

## Run

```bash
uv run python -m agents.intake run path/to/event.pdf # or event.json: both files are needed, name either
uv run python -m agents.intake run path/to/events/   # every event in the folder, sorted
uv run pytest agents/intake                          # offline: fake EHR, scripted model
uv run pytest -m e2e agents/intake -v                # live: events/ against Medplum
```

For each event it prints the summary, saves it next to the event as `<event>.md`, and
prints one line:

```
fax-2026-12-21-1528  READY  20.9s  $0.0112  4 tool calls
```

Page text comes only from OCR of the page images (each page read twice, about 1.5 s per page). The event JSON holds
the sender, recipient and received time, and is refused if it has `pages`. The PDFs in `events/` have no text layer,
and a test keeps it that way.

An invalid event, an EHR failure the agent cannot recover from, a model error or a READY that is still refused after two
rewrites prints `<file>  ERROR  <reason>`, and the run moves on to the next event. The event's older summary is removed,
because it could still say READY. The last line totals the run: events, count per outcome, total cost and
mean seconds. The exit code is 1 if any event errored.

Cost is the model's list price for the tokens used (`$-` when the price is unknown). On the Codex subscription it is
what the run would cost on the API, not what is billed.

## Viewer

A read-only page for checking a summary against the fax: the referral list, the page image, and the summary. Clicking
a quote opens its page and highlights it; a quote that isn't on the page it cites says so.

```bash
(cd web/intake && npm ci && npm run build)   # once, and after changing web/intake
uv run python -m agents.intake serve         # http://localhost:8010
```

`run` records each event in the Postgres table `healthcare_intake.jobs` (Supabase, through `DATABASE_URL`): one row per
event, replaced when the event runs again. Without a database, `run` says so and still prints and saves the summary.
The viewer has no login, so it is served only to this machine. It draws pages from the PDF on disk; if the file is
gone or has changed since it was read, it shows the OCR text instead. A `run` killed outright (not Ctrl-C) leaves its
event "In progress" until it is run again.

**The staff app** is the same page with a dashboard and a work queue, for people who sign in. It has its own server,
[hosted/](../hosted/README.md), and shows only the synthetic referrals in `events/`. The page is published as the built
files only, at https://priorclear.lifeopsapp.com, on AWS Amplify (app `d24iglyoig5tyc`, `us-east-1`). They hold no referral, summary or fax image: the page
asks the server for those, and the server answers only members of staff. How to publish it is in the server's README.
The app's first rule
redirects its old address, `https://main.d24iglyoig5tyc.amplifyapp.com`, to the new one (302): keep it.

For page development: `serve` in one terminal, `cd web/intake && npm run dev` in another.

## Environment

| Variable | Default | What |
| --- | --- | --- |
| `INTAKE_MODEL` | `openai-codex:gpt-6.1-terra` | Any Pydantic AI model string. |
| `MEDPLUM_BASE_URL` | none | The Medplum server, from `.env`. |
| `MEDPLUM_CLIENT_ID` | none | Client credentials, from `.env`. |
| `MEDPLUM_CLIENT_SECRET` | none | Client credentials, from `.env`. |
| `GOOGLE_FHIR_STORE` | none | The full URL of a Google Cloud Healthcare API store, ending in `/fhir`. If set, the agent reads patients and coverage there instead of from Medplum. It signs in as the Google Cloud service account it runs as, so this does not work on your own machine. |
| `DATABASE_URL` | none | Supabase Postgres, from `.env`. Optional for `run`, needed by the viewer. |
| `LOGFIRE_TOKEN` | none | Send traces to Pydantic Logfire. Read from the repo's `.env` like the Medplum values, so worktree runs are traced too. A `.logfire/` folder from `logfire auth` works as well. Without either, nothing is sent. |
