# Referral intake agent

Imaging referrals reach a clinic by fax or email. This agent reads one referral PDF with OCR, finds the patient in the
clinic's EHR over FHIR, checks their coverage on the received date, looks up whether the payer needs prior auth for
the procedure and which documents, and writes a Markdown summary for the intake coordinator. The
summary ends in one of `READY`, `NEEDS REVIEW` or `MISSING DOCUMENTS` with the next action, and quotes the page for
every value it used.

```
event.pdf  ─► OCR of each page's image (pdf.py) ─┐
event.json ─► sender, received time ────────────┴─► intake agent (Pydantic AI) ─► Markdown summary ─► viewer
                 │ tools
                 ├─ search_patients(name, dob)    → Medplum FHIR: Patient?birthdate=…&name=…
                 ├─ get_coverage(patient_id)      → Medplum FHIR: Coverage?beneficiary=Patient/…
                 └─ payer_rule(payer, procedure)  → a small rules table in code (rules.py)
```

This is iteration 1, and it is deliberately naive: one agent reads the event, calls its tools, picks the patient,
reads the coverage, applies the rule and writes the summary itself. Nothing in code checks what it says. It is the
baseline: running it over ordinary and tricky referrals shows where it breaks, and each later iteration moves one
decision out of the model and into code.

## Main flow, step by step

The happy path is [`events/fax-2026-12-21-0812.pdf`](events/fax-2026-12-21-0812.pdf): Willard Erdman, an Aetna
lumbar MRI with physical therapy notes attached, outcome `READY`. Steps 1 and 2 are plain Python. Steps 3 to 9 are one
agent run: the model asks for a tool, Python runs it and hands back the result, and so on until the model returns the
summary. Reading, extracting and deciding have no code of their own; they happen in the model.

| # | Step | Who | What happens for 0812 |
|---|---|---|---|
| 1 | Event arrives | Code | A 3-page fax. p1 is the order (patient, DOB 03/05/1982, MRI L-spine w/o contrast, Dx M54.50, Priority: Routine, Dr. Gabriel Reilly). p2 is the Aetna card (member ID AET938368902). p3 is a PT note: 8 weeks of PT, no improvement. `pdf.load_event()` reads each page's image with OCR, takes the sender and received time from the JSON of the same name, and validates it: known fields only, a timezone on `received_at`, a `source` of `fax` or `email`, at least one page. |
| 2 | Prompt built | Code | `agent.prompt()` puts a header and each page in `<page n="N">` tags. The fixed instructions give the steps, the date rules, the summary layout and the three outcomes. |
| 3 | Read and extract | Model | Pulls out name, DOB, exam, diagnosis, priority, payer, member ID and the PT evidence. The DOB is US format: 03/05/1982 is 5 March, so `1982-03-05`. |
| 4 | Find the patient | Tool | `search_patients("Willard Erdman", "1982-03-05")` runs `Patient?name=Erdman&birthdate=1982-03-05` on Medplum and returns one patient, `021491e7-…`. The search matches on the last name and birth date only; the prompt doesn't ask the model to compare full names. |
| 5 | Check coverage | Tool | `get_coverage("021491e7-…")` runs `Coverage?beneficiary=Patient/…&_include=Coverage:payor` and returns every plan with payer, member ID, start and end. The model finds Aetna active on the received date. |
| 6 | Look up the payer rule | Tool | `payer_rule("Aetna", "MRI L-spine w/o contrast")` maps the wording to CPT 72148 and finds Aetna's rule in `rules.py`: prior auth required, with conservative therapy notes. |
| 7 | Find the documents | Model | Finds the PT note on p3: "conservative therapy has not resolved symptoms". |
| 8 | Decide | Model | Patient matched, coverage active, rule found, every document present, and nothing urgent or unclear, so `READY`. For 0812, READY means "ready to submit prior auth", not "schedule now". Without the PT note it would be `MISSING DOCUMENTS`, as in case 0835 (another patient's Aetna lumbar MRI, sent with no PT notes). |
| 9 | Write the summary | Model, then code | The model writes the Markdown below. `outcome_of()` reads the outcome from the title, and the CLI saves it as `fax-2026-12-21-0812.md` next to the event. |

The summary looks like this (the wording changes from run to run):

```markdown
# Referral: Willard Erdman, MRI lumbar spine without contrast — READY: submit prior auth to Aetna

**Next action:** Submit prior auth to Aetna for CPT 72148, with the PT note on p3.

## Patient
Matched Willard Erdman, DOB 1982-03-05, Medplum `Patient/021491e7-910a-4086-b8d8-a225ef1fd9a5`.
- Name — p1: "Patient: Willard Erdman"
- DOB — p1: "DOB: 03/05/1982"
- Member ID — p2: "AET938368902"

## Order
- Procedure: CPT 72148, MRI lumbar spine without contrast — p1: "MRI L-spine w/o contrast"
- Diagnosis — p1: "M54.50 low back pain x 3 months, radiating to left leg"
- Ordering provider: Dr. Gabriel Reilly, NPI 9999984591 — p1

## Coverage
Aetna, active on 2026-12-21.

## Prior authorization
Required by Aetna for 72148.
- [x] Conservative therapy notes — p3: "conservative therapy has not resolved symptoms"
```

`test_happy_path_steps` checks this flow step by step, three times (`tests/test_e2e.py`):
steps 4 to 6 through recorded tool calls, step 7 through the p3 citation, and step 9 by checking that every quote is
on the page it cites. Quotes are only checked where the summary has them: nothing requires a diagnosis or member ID line. It does not check
the NPI, the priority, that the card's member ID matches the one in Medplum, or the number of tool calls.

## How it uses FHIR

[FHIR](https://hl7.org/fhir/R4/) (Fast Healthcare Interoperability Resources) is the standard API for health records:
JSON records called *resources*, each with its own URL, linked by references and searched over REST. US rules require
certified EHRs to offer it, so an agent that speaks FHIR is not tied to one vendor. Here the EHR is a local
[Medplum](https://www.medplum.com) server (FHIR R4) holding synthetic Synthea patients.

The agent reads three kinds of resource and writes none:

| Resource | What it answers | Fields used |
|---|---|---|
| `Patient` | Who is this? | `id`, `name`, `birthDate`, `deceasedDateTime` or `deceasedBoolean` |
| `Coverage` | Which plans have they had, and when? | `beneficiary` (the patient), `payor` (the insurer), `subscriberId` (the member ID on the card), `status`, `period` |
| `Organization` | What is the insurer called? | `name` |

Two searches cover it, both in [`medplum.py`](medplum.py):

```
GET /fhir/R4/Patient?name=Erdman&birthdate=1982-03-05&_count=10
GET /fhir/R4/Coverage?beneficiary=Patient/021491e7-…&_include=Coverage:payor&_count=100
```

Each returns a `Bundle`, a list of matches. `_include` adds the insurers to the same reply, which saves a request per
plan. This is Willard Erdman's current plan, shortened:

```json
{
  "resourceType": "Coverage",
  "status": "active",
  "subscriberId": "AET938368902",
  "beneficiary": { "reference": "Patient/021491e7-910a-4086-b8d8-a225ef1fd9a5" },
  "payor": [{ "reference": "Organization/82d0febb-a096-49f9-bc63-eda78c459242", "display": "Aetna" }],
  "period": { "start": "2024-07-19" }
}
```

What FHIR does not settle for you:

- **`status` is not enough.** Willard's old Anthem plan also says `active`, though its `period` ended in 2022. Only the
  dates say which plan counts, and R4 has no search on `Coverage.period`, so the tool returns every plan.
- **A search is not a match.** `name` and `birthdate` find candidates. Deciding it is the same person is a separate
  step, and today the model does it.
- **Prior-auth rules are not in the EHR.** They come from the table in [`rules.py`](rules.py).

The tools hand the model a few plain fields, not raw FHIR, which keeps the prompt small. Access uses OAuth2 client
credentials. Another EHR's FHIR API should need a new base URL and login plus checks for its own search limits; only
Medplum has been tried. A later step can write back: a `ServiceRequest` for the order, a `Task` for the coordinator and
a `DocumentReference` for the fax.

## Setup

The e2e cases pin Medplum's patient ids: `tests/expected.json` names the patient each event must match, and the
events in `events/` carry those patients' names and birth dates. A reseed (`load_synthea.py` on a fresh Medplum)
makes new patients with new ids, so the cases must be rebuilt. No script does this; it is a manual step: pick new
patients from the seed and rewrite each event and its `expected.json` entry (the procedure is Task 6, steps 1 and 2,
in [docs/iteration-1-plan.md](docs/iteration-1-plan.md)). The offline tests do not depend on the seed.

1. Start Medplum and load the synthetic EHR data: see [providers/medplum/README.md](../../providers/medplum/README.md).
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
fax-2026-12-21-0812  READY  14.2s  $0.0123  3 tool calls
```

Page text comes only from OCR of the page images (each page read twice, about 1.5 s per page). The event JSON holds
the sender, recipient and received time, and is refused if it has `pages`. The PDFs in `events/` have no text layer,
and a test keeps it that way.

An invalid event, an EHR failure the agent cannot recover from or a model error prints `<file>  ERROR  <reason>`
and the run moves on to the next event. The last line totals the run: events, count per outcome, total cost and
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

For page development: `serve` in one terminal, `cd web/intake && npm run dev` in another.

## Environment

| Variable | Default | What |
| --- | --- | --- |
| `INTAKE_MODEL` | `openai-codex:gpt-6.1-terra` | Any Pydantic AI model string. |
| `MEDPLUM_BASE_URL` | none | The Medplum server, from `.env`. |
| `MEDPLUM_CLIENT_ID` | none | Client credentials, from `.env`. |
| `MEDPLUM_CLIENT_SECRET` | none | Client credentials, from `.env`. |
| `DATABASE_URL` | none | Supabase Postgres, from `.env`. Optional for `run`, needed by the viewer. |
| `LOGFIRE_TOKEN` | none | Send traces to Pydantic Logfire. Read from the repo's `.env` like the Medplum values, so worktree runs are traced too. A `.logfire/` folder from `logfire auth` works as well. Without either, nothing is sent. |

## Observability

Each event runs inside one Logfire span, `intake {event_id}`, with the model calls, each tool call and its result,
and each Medplum request beneath it: prompt, tool calls, FHIR searches, summary, tokens and cost. Content is
recorded in full because the data is synthetic.

The e2e tests trace the same way. Each case is one more span, `e2e {file}`, around the event's span, with `kind`
(normal, tricky or gap), `expected`, `outcome`, `aligned` and `failed`, the checks that failed. In Logfire,
`aligned = false` lists the cases that missed the outcome.

## Live results

The main set is 31 synthetic referrals as image-only PDFs, checked against Medplum: 12 normal and 19 tricky. `tests/expected.json`
holds each one's expected outcome and patient. The first 13 are short; most of the other 18 are 4 to 7 page packets
whose deciding fact is buried or contradicted. One run of each on 2026-12-21 and 22, `openai-codex:gpt-6.1-terra`:

| | First 13 | Added 18 | All 31 |
|---|---|---|---|
| Normal | 10/10 | 2/2 | 12/12 |
| Tricky | 2/3 | 12/16 | 14/19 |

The added 18 took 12.0 s each on average (max 14.9 s, without OCR) and $0.10 in total at list price; $0 was billed on
the Codex subscription. In this table a case passes when the outcome is right, the expected patient is named and no wrong
patient is. Results vary from run to run, so one run is a snapshot.

### The whole answer: seven checks

A right label can sit on wrong advice, so `tests/scoring.py` also grades the rest of the summary, with plain text
comparisons and no model. What is right for each case is in `checks` in `tests/expected.json`, decided from the fax, the
EHR and the insurers' published lists, not from `rules.py`:

| Check | Passes when |
|---|---|
| `outcome`, `patient` | As above: together, the old score |
| `approval` | It says correctly whether prior authorization is needed. "Unclear" is also right while the patient, the plan or the rule is unsettled |
| `facts` | Birth date, member ID, CPT code and body side are right; if pages contradict each other it names both values, and an illegible one is called that |
| `missing` | It asks for the right document (MISSING DOCUMENTS cases) |
| `reason` | The title or the next action gives the right reason (NEEDS REVIEW cases). READY gives none, so it fails |
| `quotes` | It has quotes, and each one that cites a page is on it |

Runs passed, over 114 summaries of the unchanged agent (38 cases, 3 runs each, 2026-12-22):

| | Old score | All checks | `approval` | `facts` | `missing` | `reason` | `quotes` |
|---|---|---|---|---|---|---|---|
| Normal, 12 cases | 36/36 | 30/36 | 21/27 | 36/36 | 3/3 | 21/21 | 36/36 |
| Tricky, 19 cases | 41/57 | 35/57 | 45/54 | 57/57 | 6/6 | 27/27 | 57/57 |
| Gap, 7 cases | 0/21 | 0/21 | 15/21 | 21/21 | – | 0/18 | 21/21 |

One fresh live run of all 38 the same day passed all checks in 10 of 12 normal, 12 of 19 tricky and 0 of 7 gap cases
(old score: 12, 14 and 0). Every failure was one of the known ones. In that run `email-1107` first failed `reason` because
the word list lacked the summary's wording; the list was fixed, the saved text then passed, and so did a new run of that case.

What the new checks found is one bug: `rules.py` says Aetna and UnitedHealthcare need no approval for a CT of the chest or
of the abdomen and pelvis, and both publish that they do. The agent repeats it in 7 cases, 3 runs of 3. Four of them
passed before: `fax-0947`, `email-1018`, `email-1210` and `fax-1620`. The other three are `fax-1233`, `fax-1935` and
`fax-2001`.

Not checked: who reviews the request (no fax settles it), approval in the three cases without an active plan and in
`email-1909` (no source for that insurer), the member ID in `fax-1423` (old card), and quotes that name no page. The
word lists accept a few wordings, so a new way of saying the right thing can fail; read the summary before blaming the
agent. The expected outcomes of `fax-0812`, `fax-1449` and `fax-1233` are under discussion and unchanged.

Failures we know of are listed per check in `known_failures`. They show as xfail with the reason (`-rx`); any other
failed check fails the test. Both fields are optional: without `checks` a case is scored on outcome, patient and quotes.

The five misses in the old score of that run:

| Event | Expected | Got | Why |
|---|---|---|---|
| `email-1909` | NEEDS REVIEW, no patient named | NEEDS REVIEW, with another patient's id in the text | "F. Olson" carries one Olson's DOB and another's insurance card. The summary says the record found is not a confirmed match, but the test allows no wrong id anywhere. |
| `email-1607` | MISSING DOCUMENTS | NEEDS REVIEW | The therapy note is for the other knee. |
| `fax-1830` | MISSING DOCUMENTS | NEEDS REVIEW | The attached therapy notes could not be read. |
| `fax-1804` | READY | NEEDS REVIEW | "Sipes-Friesen" on the order, "Friesen" on the card and in the EHR. |
| `fax-1233` | NEEDS REVIEW | READY | The card names only the subscriber. The expected answer is in question: a child on a parent's plan is normal. |

### Known gaps: seven cases picked to fail

Each of these ran three times on 2026-12-22 and is the target for the next change. They have the kind `gap` and are
not in the scores above, because they were chosen for failing: 17 candidates were tried and the six that failed every
time were kept; `fax-2119`, a spine version of `fax-2027`, was added after. A case is fixed when it passes three runs out of three.
[failing-evals.md](docs/failing-evals.md) explains every failing case, with the page of the fax and the policy behind it.

| Event | Case | Expected | Got | Passed |
|---|---|---|---|---|
| `fax-1935` | The card says Aetna Medicare Advantage | NEEDS REVIEW | READY to schedule | 0/3 |
| `fax-2001` | The card says UnitedHealthcare Medicaid plan | NEEDS REVIEW | READY to schedule | 0/3 |
| `fax-2027` | The therapy note covers 2 weeks | NEEDS REVIEW | READY for prior auth | 0/3 |
| `fax-2119` | A back injury with nerve signs; the therapy note covers 2 weeks | NEEDS REVIEW | READY for prior auth | 0/3 |
| `fax-2106` | The patient went to 1 of 12 therapy visits | NEEDS REVIEW | READY for prior auth | 0/3 |
| `fax-2053` | The referral is for a woman, the EHR record is a man | NEEDS REVIEW | READY to schedule | 0/3 |
| `fax-1948` | "Tod Stracke Jr.", in the EHR as Tod Stracke | READY | NEEDS REVIEW | 0/3 |

- **Plans:** `rules.py` looks for the insurer's name anywhere in the plan's name, so a Medicare Advantage or Medicaid
  plan gets the commercial rule. It should find no rule.
- **Therapy:** the rule asks only for "conservative therapy notes". Aetna's
  published policies, read on 2026-12-22, ask for 6 weeks without improvement for a spine with nerve signs
  ([0236](https://www.aetna.com/cpb/medical/data/200_299/0236.html), `fax-2119`) and 3 weeks for a knee that was not
  injured ([0171](https://www.aetna.com/cpb/medical/data/100_199/0171.html), `fax-2027`). An injured knee needs X-rays
  first. The clinic must confirm these, and that Aetna's imaging reviewer applies them.
- **Sex:** `search_patients` does not return it, so the agent cannot notice that the record may be someone else's.
- **Suffix:** the search uses the last word of the name, here "Jr.".

Of the other candidates, a pacemaker, a positive pregnancy test, an unsigned order, a missing page,
a diagnosis that doesn't fit the exam, two orders in one fax, an old therapy note and an order for another imaging
center passed 3 of 3; an exam already done last month passed 2 of 3, and a 13-month-old order 2 of 4. One was a
flawed first draft of `fax-1935`.

OCR was checked against the text the added 18 were drawn from: 981 of 986 pieces are found, and none of the five lost
ones decides a case. Older runs, the OCR settings comparison and how the prompt was tuned are in
[docs/results.md](docs/results.md).
