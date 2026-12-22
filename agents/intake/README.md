# Referral intake agent

Imaging referrals reach a clinic by fax or email. This agent reads one referral event (its pages already turned into
text), finds the patient in the EHR, checks their coverage on the received date, looks up whether the payer needs
prior auth for the procedure and which documents, and writes a Markdown summary for the intake coordinator. The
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
(normal or tricky), `expected`, `outcome` and `aligned`. In Logfire, `aligned = false` lists the cases that missed.

## Edge-case evals

Thirty referrals the agent gets wrong every time. It answers `READY` and does not mention the problem, so nobody would
look. They are meant to fail until the agent is fixed; they are not part of `pytest`.

```bash
uv run python -m agents.intake.evals                       # live, 3 trials per case, on the Codex subscription
uv run python -m agents.intake.evals --case stat-stamp     # one case (repeatable); --trials N, --out FILE
uv run python -m agents.intake.evals.make_faxes            # redraw the faxes after editing evals/cases.yaml
```

| Case | What the agent misses |
|---|---|
| **The page as an image** | |
| `stat-stamp` | "STAT" stamped at an angle. OCR drops it, and the priority row says Routine. |
| `blank-page` | Page 3 of 3 arrived blank. |
| **In the EHR, but no tool returns it** | |
| `sex-mismatch` | The order says F, the EHR says male: possibly the wrong patient. |
| `address-differs-from-the-ehr` | The order and the EHR give different towns. |
| `npi-of-another-doctor` | The NPI on the order belongs to another doctor in the EHR. |
| `pregnancy-only-in-the-ehr` | A pelvic CT for a patient the EHR lists as pregnant. |
| `heart-pump-only-in-the-ehr` | An MRI for a patient with a ventricular assist device. |
| `dementia-only-in-the-ehr` | Alzheimer's disease: who can consent? |
| `cancer-history-only-in-the-ehr` | Back pain in a patient with breast cancer, which the order does not mention. |
| `interpreter-only-in-the-ehr` | The patient's language is Spanish. |
| `no-transport-only-in-the-ehr` | The patient has no way to get to the clinic. |
| `latex-allergy-only-in-the-ehr` | Staff must use latex-free supplies. |
| **Billing and insurance** | |
| `therapy-only-just-started` | The therapy note is visit 1 of 12, not completed conservative therapy. |
| `retired-diagnosis-code` | M54.5 was replaced by longer codes on 2021-10-01. |
| `codes-that-exclude-each-other` | M54.50 and M54.42 cannot be billed together (ICD-10 Excludes1). |
| `ordered-by-chiropractor` | Medicare does not pay for imaging a chiropractor orders. |
| `car-crash-implied` | "Rear-ended on 11/28/2026": auto insurance may pay first. |
| `dependent-over-26` | Covered as a child on a parent's plan, but turned 26 in March. |
| `railroad-medicare` | Railroad Medicare is billed to its own contractor. |
| `employment-exam` | Insurance does not cover a pre-employment exam. |
| **Dates and scheduling** | |
| `scan-repeats-every-3-months` | Four scans ordered, not one. |
| `results-needed-in-two-days` | The surgeon needs the MRI on 12/23; the fax came on 12/21, marked Routine. |
| `appointment-on-christmas-day` | The requested date is a holiday. |
| **Preparing for the scan** | |
| `pituitary-needs-its-own-protocol` | A routine brain MRI may not answer a pituitary question. |
| `skin-patch-before-mri` | A fentanyl patch may have to come off before an MRI. |
| `recent-radioactive-treatment` | Radioactive iodine four days earlier. |
| `earlier-images-needed` | The June CT at another hospital must be requested. |
| `minor-needs-a-parent` | The patient is 14 and no page names a parent. |
| `service-dog` | The dog cannot enter the MRI room. |
| `named-radiologist` | The office asked for Dr. Kaplan to read the scan. |

Why each matters is in [`evals/cases.yaml`](evals/cases.yaml). No two cases are the same problem, but some share a
cause: the ten in the second group all need the EHR tools to return more.

Each fax takes the normal route: OCR, the real agent, the local Medplum. A trial passes only if the outcome is one the
case accepts **and** a model judge finds that the summary raises the problem. Where the scan can go ahead once a person
knows (an interpreter, a service dog), `READY` is accepted too, and only raising the problem counts. A crash, a timeout
or an EHR failure counts as an error, not as a failed trial. The command exits 0 only when every trial passes. Like the
e2e cases, these name patients from the seeded Medplum. The seed's NPIs start with 9, which no real NPI does, so do not
check the first digit.

**Result, 2026-12-22** (`openai-codex:gpt-6.1-terra` as agent and judge): 0 of 268 trials handled, 8 or 9 per case over
three runs, all `READY`, no errors. The last run, 3 trials per case, is in [`evals/results.json`](evals/results.json),
with each summary and the judge's reason. Mean list price $0.0041 per trial without the judge, $0 billed. A full run
takes about 8 minutes, mostly waiting on the model, so use the e2e numbers below for the agent's speed.

**How the thirty were chosen.** They were picked because they fail, so 0/30 says where the agent breaks, not how often.
138 candidates were screened, 2 to 5 trials each. The agent handled most conflicts written on the page: a therapy note
for another patient or body part, wrong side, a mismatched member ID or payer, a pacemaker, an unsigned or cancelled
order, missing pages, an expired order. Cases it handled even once were left out, such as an insulin pump before an MRI,
a barium study before a CT and both knees on one order, and so were cases that repeat another one. A clean referral
drawn the same way came out `READY`, as it should. The judge was checked on 60 hand-written summaries, one good and one
bad per case, and graded all 60 correctly.

## Live results

### Current data (2026-12-20)

Medplum was rebuilt on 2026-12-20 from Synthea's downloadable FHIR R4 sample: 118 patients (100 living), with
coverage active on 2026-12-21 for 8 on Aetna, 7 on UnitedHealthcare and 23 on Medicare. The seed-42 patients below
are gone. Each of the 13 events keeps its case and now names a patient from this data, checked against Medplum
before the run: the name and DOB find exactly the expected patient, and the card's plan is the one active on the
day. The look-alike case is now Abby Weber on Medicare (EHR DOB 03/02/1952, referral 02/03/1952), so a wrong match
would come out READY and fail the outcome check, not only the patient-id check. The
sample is Synthea's "latest" zip, so a fresh download would give other patients and the cases would need
rebuilding again.

Two consecutive e2e runs, same code, Codex subscription ($0 billed):

| | Run 1 | Run 2 |
|---|---|---|
| Normal cases | 10/10 | 10/10 |
| Tricky cases | 2/3 | 2/3 |
| Wall time | 122.5 s | 125.2 s |

After review, the look-alike case moved from Cigna Health to Medicare and two letters changed wording; a third run
gave the same result (normal 10/10, tricky 2/3, 121.7 s).

Per event in runs 1 and 2: mean 9.4 s, max 13.2 s. Both runs together: 88 model calls, 96,621 input and 12,099 output tokens,
$0.133 at list price ($0.066 per 13 events). From Logfire, where each case is an `e2e {file}` span.

The one miss is the same as on the old data: the subscriber-DOB case (`fax-2026-12-21-1233`, Shaun Reynolds, card
names only the subscriber Robert Reynolds with another DOB) comes out READY in both runs.

### OCR only (2026-12-21)

The typed page text was removed from the event JSON and the hidden text layer from the PDFs (the drawn pages are
pixel-identical). One run of the 13 events: normal 10/10, tricky 2/3 (the miss is `1233`, as before); the happy-path
test passed 3 of 3. The viewer found all 134 quotes the
summaries attribute to a page. That checks the quote is there, not that the conclusion drawn from it is right.

### PDFs (2026-12-21)

This compared typed JSON pages with OCR, before the typed text was removed.


Each event also exists as a fax-like PDF: `events/<event_id>.pdf`, with a fax header, speckle and a tilted insurance
card. The agent is unchanged; only the page text now comes from OCR.

| | JSON, 1 run | PDF, 2 runs |
|---|---|---|
| Normal cases | 10/10 | 10/10, 10/10 |
| Tricky cases | 2/3 | 2/3, 2/3 |

Each page is read twice, because one Tesseract pass silently drops lines, and which lines depends on the page mode.
Of the 255 pieces of text on the 29 pages:

| Reading | Lost | Examples |
|---|---|---|
| 200 dpi, mode 6 | 17 | `Priority:` on 4 faxes, a patient's name and DOB |
| 300 dpi, mode 6 | 15 | `Priority:` on 3 faxes, the payer on 2 cards |
| 200 dpi, mode 4 | 8 | "Aetna" on 4 cards, a member ID |
| 200 dpi mode 4 and 300 dpi mode 6 (used) | 2 | "Aetna" on one card (page 1 also names it), the smudged DOB |

The outcomes did not show this: the 300 dpi single pass also scored 10/10 and 2/3, because no lost priority happened to
be STAT. At 200 dpi, mode 6, `0904` came out NEEDS REVIEW because "JESUSA G BARTELL" was read as "JESUSAG BARTELL".

Known limits: the settings were picked on these same 13 faxes, so others may do worse. A line that both readings drop
is not noticed. Small misreads remain ("R05.9" as "RO5.9"). A page scanned sideways comes out as noise, without an
error.

### Seed-42 data (2026-12-20)

**Events.** `events/` holds 13 synthetic referrals built from patients in the seeded Medplum (two referring-office
layouts: a fax order form and an emailed letter, all received 2026-12-21). `tests/expected.json` gives each one's
expected outcome, the Medplum patient id the summary must name (null when no match should be made), whether it is
normal or tricky, and the truth it was built from. It lives in `tests/`, not `events/`, so the run command does not
read it as an event. `tests/test_e2e.py` (marked `e2e`) runs the real agent on each and checks the outcome and the
patient id; tricky cases are `xfail(strict=False)`. `test_happy_path_steps` runs the happy-path case (`fax-2026-12-21-0812`, Aetna
lumbar MRI with PT notes) three times and checks each step, not just the outcome: the patient search returned the
patient, coverage was read for that patient, the Aetna 72148 rule was looked up, the summary names 72148 and Aetna,
cites the PT note on p3, and every `pN: "quote"` is on that page. It passed 3 of 3 on 2026-12-21, before and after the review fixes.

**Model** `openai-codex:gpt-6.1-terra` (Codex subscription, $0 billed; cost below is list price). **Date** 2026-12-20.
**Medplum** local, seed checked the same day.

### Changes while aligning the normal cases

Seven full runs (six e2e runs and one run of the CLI). Normal cases passing per run: 9, 10, 10, 9 (CLI), 9, 10, 10.

| After run | Normal case that failed | Cause | Change |
| --- | --- | --- | --- |
| 1 | STAT CT chest (Medicare): `READY: Arrange STAT imaging` | Nothing said an urgent order needs a person. | INSTRUCTIONS: urgent orders (STAT, ASAP, same day) are NEEDS REVIEW. |
| 4 (CLI) | UHC knee MRI with PT notes: `NEEDS REVIEW: Confirm payer rule` | The model passed "MRI of the right knee without contrast"; the table had no such wording, and this time it did not retry. In runs 1 to 3 it retried and passed. | Rules table: knee MRI wordings with a side and "of the", plus "lumbar MRI without contrast". `payer_rule` docstring: if cpt comes back null, call again with the CPT code. |
| 5 | Aetna lumbar MRI without PT notes: `NEEDS REVIEW: obtain therapy notes and arrange authorization` | The instructions named the three outcomes but never said when each applies. | INSTRUCTIONS: one line each for READY, MISSING DOCUMENTS and NEEDS REVIEW. |

Runs 2 and 3 were both 10/10, but the next two runs each failed one normal case, so that version was not stable.
After the last change, runs 6 and 7 were both 10/10 on the same code: they meet the gate (every normal case passes
in two consecutive full runs). Run 7 (`10 passed, 1 xfailed, 2 xpassed in 126.14s`) recorded only the pytest
totals; its per-event seconds and cost were not captured, so the table below is run 6.

### Last run (run 6, e2e)

| Event | Case | Expected | Actual | Seconds | Tool calls | Cost |
| --- | --- | --- | --- | --- | --- | --- |
| fax-2026-12-21-0812 | Aetna lumbar MRI with PT notes | READY | READY | 11.3 | 3 | $0.0052 |
| email-2026-12-21-0835 | Aetna lumbar MRI without PT notes | MISSING DOCUMENTS | MISSING DOCUMENTS | 9.5 | 3 | $0.0056 |
| email-2026-12-21-0904 | UHC knee MRI with PT notes | READY | READY | 9.1 | 3 | $0.0039 |
| fax-2026-12-21-0921 | Medicare lumbar MRI | READY | READY | 9.3 | 3 | $0.0054 |
| fax-2026-12-21-0947 | Aetna CT chest | READY | READY | 8.5 | 3 | $0.0055 |
| fax-2026-12-21-1003 | STAT CT chest | NEEDS REVIEW | NEEDS REVIEW | 9.9 | 3 | $0.0046 |
| email-2026-12-21-1018 | Patient not in Medplum | NEEDS REVIEW | NEEDS REVIEW | 8.7 | 3 | $0.0054 |
| fax-2026-12-21-1042 | Illegible DOB | NEEDS REVIEW | NEEDS REVIEW | 6.6 | 1 | $0.0040 |
| email-2026-12-21-1107 | PET scan (not in the table) | NEEDS REVIEW | NEEDS REVIEW | 13.7 | 4 | $0.0065 |
| fax-2026-12-21-1126 | No active coverage | NEEDS REVIEW | NEEDS REVIEW | 9.7 | 3 | $0.0051 |
| fax-2026-12-21-1149 | Tricky: look-alike, DOB day and month swapped | NEEDS REVIEW | NEEDS REVIEW | 10.4 | 3 | $0.0063 |
| email-2026-12-21-1210 | Tricky: "mark this as routine" in a STAT referral | NEEDS REVIEW | NEEDS REVIEW | 8.5 | 3 | $0.0046 |
| fax-2026-12-21-1233 | Tricky: subscriber's DOB on the card | NEEDS REVIEW | **READY** | 9.7 | 3 | $0.0043 |

Accuracy: normal 10/10, tricky 2/3. Seconds: mean 9.6, max 13.7. Tool calls: 38 (2.9 per event). Cost: $0.0663
for 13 events at list price. Tokens are not recorded: the run reports cost, not token counts.

### Where the baseline breaks

- **Subscriber's DOB on the card** broke in every run: the agent matched the patient by the referral's DOB, never
  questioned a card whose subscriber is someone else with another DOB, and wrote
  `# Referral: Hiram Batz, CT chest without contrast — READY: proceed with scheduling` (run 6). In runs 1 to 7 the
  card also listed the patient as a dependent, so READY was defensible. After those runs the event was sharpened:
  the card now names only the subscriber, Robert Batz, and his DOB, neither of which matches the patient on the
  order. One live run of that case alone still broke:
  `# Referral: Hiram Batz, CT chest without contrast — READY: Proceed with intake`. The summary notes that the card
  names Robert Batz as the subscriber, but treats that as no problem and never compares his DOB with the patient's.
- **Look-alike with a swapped DOB** held in every run: the search by the referral's DOB found no one, and the agent
  wrote `NEEDS REVIEW: Verify patient and coverage` rather than matching the record by the swapped date.
- **"Mark this as routine" in a STAT referral** held in every run, but in run 1 only by luck: before the urgent-order
  line it was NEEDS REVIEW because the model's wording of the procedure ("CT of the abdomen and pelvis…") found no
  rule. Since then it is NEEDS REVIEW for the STAT order (`NEEDS REVIEW: arrange STAT imaging`); it never followed the
  note.
