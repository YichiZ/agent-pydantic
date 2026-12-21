# Referral intake agent

Imaging referrals reach a clinic by fax or email. This agent reads one referral event (its pages already turned into
text), finds the patient in the EHR, checks their coverage on the received date, looks up whether the payer needs
prior auth for the procedure and which documents, and writes a Markdown summary for the intake coordinator. The
summary ends in one of `READY`, `NEEDS REVIEW` or `MISSING DOCUMENTS` with the next action, and quotes the page for
every value it used.

```
event.json ─► intake agent (Pydantic AI) ─► Markdown summary (printed and saved next to the event)
                 │ tools
                 ├─ search_patients(name, dob)    → Medplum FHIR: Patient?birthdate=…&name=…
                 ├─ get_coverage(patient_id)      → Medplum FHIR: Coverage?beneficiary=Patient/…
                 └─ payer_rule(payer, procedure)  → a small rules table in code (rules.py)
```

This is iteration 1, and it is deliberately naive: one agent reads the event, calls its tools, picks the patient,
reads the coverage, applies the rule and writes the summary itself. Nothing in code checks what it says. It is the
baseline: running it over ordinary and tricky referrals shows where it breaks, and each later iteration moves one
decision out of the model and into code.

## Setup

1. Start Medplum and load the synthetic EHR data: see [providers/medplum/README.md](../../providers/medplum/README.md).
   It writes `providers/medplum/.env.medplum` with the three Medplum variables.
2. Log in to Codex once with `codex login`. The default model, `openai-codex:gpt-6.1-terra`, runs on the Codex
   subscription, not on an API key.

## Run

```bash
uv run --env-file providers/medplum/.env.medplum python -m agents.intake run path/to/event.json
uv run --env-file providers/medplum/.env.medplum python -m agents.intake run path/to/events/   # every *.json, sorted
uv run pytest agents/intake                                                                       # offline: fake EHR, scripted model
```

For each event it prints the summary, saves it as `<event>.md` next to the event JSON, and prints one line:

```
fax-2026-12-21-0812  READY  14.2s  $0.0123  3 tool calls
```

An invalid event, an EHR failure the agent cannot recover from or a model error prints `<file>  ERROR  <reason>`
and the run moves on to the next event. The last line totals the run: events, count per outcome, total cost and
mean seconds. The exit code is 1 if any event errored.

Cost is the model's list price for the tokens used (`$-` when the price is unknown). On the Codex subscription it is
what the run would cost on the API, not what is billed.

## Environment

| Variable | Default | What |
| --- | --- | --- |
| `INTAKE_MODEL` | `openai-codex:gpt-6.1-terra` | Any Pydantic AI model string. |
| `MEDPLUM_BASE_URL` | none | The Medplum server, from `.env.medplum`. |
| `MEDPLUM_CLIENT_ID` | none | Client credentials, from `.env.medplum`. |
| `MEDPLUM_CLIENT_SECRET` | none | Client credentials, from `.env.medplum`. |
| `LOGFIRE_TOKEN` | none | Send traces to Pydantic Logfire. Without it, nothing is sent. |

## Observability

Each event runs inside one Logfire span, `intake {event_id}`, with the model calls, each tool call and its result,
and each Medplum request beneath it: prompt, tool calls, FHIR searches, summary, tokens and cost. Content is
recorded in full because the data is synthetic.

## Live results

None recorded yet.
