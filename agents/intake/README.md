# Referral intake agent

Imaging referrals reach a clinic by fax or email. This agent reads one referral PDF with OCR, finds the patient in the
clinic's EHR over FHIR, checks their coverage on the received date, looks up whether the payer needs prior auth for
the procedure (the insurer's approval before the exam) and which documents, and writes a Markdown summary for the
intake coordinator. For two exams of one insurer, Aetna's lumbar spine and knee MRI, code also checks whether the
fax meets the insurer's published criteria. The
summary ends in one of `READY`, `NEEDS REVIEW` or `MISSING DOCUMENTS` with the next action, and quotes the page for
every value it used.

```
event.pdf  ─► OCR of each page's image (pdf.py) ─┐
event.json ─► sender, received time ────────────┴─► intake agent (Pydantic AI) ─► Markdown summary ─► viewer
                 │ tools
                 ├─ search_patients(name, dob)    → Medplum FHIR: Patient?birthdate=…&name=…
                 ├─ get_coverage(patient_id)      → Medplum FHIR: Coverage?beneficiary=Patient/…
                 ├─ payer_rule(payer, procedure)  → a small rules table in code (rules.py)
                 └─ check_criteria(payer, cpt, facts) → met, not met or unknown (criteria.py)

before a summary is accepted ─► READY check (ready.py): refuses a READY the tool results don't support
```

It began as a deliberately naive baseline: one agent reads the event, calls its tools, picks the patient, reads the
coverage, applies the rule and writes the summary itself. Running it over ordinary and tricky referrals shows where it
breaks, and each later iteration moves one decision out of the model and into code. The first decision to move is
whether an Aetna lumbar or knee MRI meets the insurer's criteria. The model still does the rest.

## Main flow, step by step

The happy path is [`events/fax-2026-12-21-1528.pdf`](events/fax-2026-12-21-1528.pdf): Machelle Satterfield, an Aetna
lumbar MRI with a physical therapy (PT) summary attached, outcome `READY`. Steps 1 and 2 are plain Python. Steps 3 to
10 are one agent run: the model asks for a tool, Python runs it and hands back the result, and so on until the model
returns a summary that passes the READY check.

| # | Step | Who | What happens for 1528 |
|---|---|---|---|
| 1 | Event arrives | Code | A 7-page fax: cover sheet (p1), order (p2), visit note (p3), medication list (p4), X-ray report (p5), PT discharge summary (p6), Aetna card (p7). `pdf.load_event()` reads each page's image with OCR, takes the sender and received time from the JSON of the same name, and validates it: known fields only, a timezone on `received_at`, a `source` of `fax` or `email`, at least one page. |
| 2 | Prompt built | Code | `agent.prompt()` puts a header and each page in `<page n="N">` tags. The fixed instructions give the steps, the date rules, the summary layout and the three outcomes. |
| 3 | Read and extract | Model | Pulls out name, DOB, exam, diagnosis, priority, payer and member ID. The DOB is US format: 06/27/1980 is 27 June, so `1980-06-27`. |
| 4 | Find the patient | Tool | `search_patients("Machelle Satterfield", "1980-06-27")` runs `Patient?name=Satterfield&birthdate=1980-06-27` on Medplum and returns one patient, `a93de2f5-…`. The search matches on the last name and birth date only; the prompt doesn't ask the model to compare full names. |
| 5 | Check coverage | Tool | `get_coverage("a93de2f5-…")` runs `Coverage?beneficiary=Patient/…&_include=Coverage:payor` and returns every plan with payer, member ID, start and end. The model finds Aetna active on the received date. |
| 6 | Look up the payer rule | Tool | `payer_rule("Aetna", "MRI lumbar spine without contrast")` maps the wording to CPT 72148 (the billing code for this exam) and finds Aetna's rule in `rules.py`: prior auth required, with conservative therapy notes, and `criteria: true`, so step 7 is needed. Conservative therapy is treatment without surgery, such as PT or medication. |
| 7 | Check the criteria | Model, then code | The model reads the facts from the pages, each with its page and quote: a weaker right ankle reflex, "R ankle 1+" (p3), PT from 09/08 to 11/17/2026 (p6), "failed conservative management" (p6). It passes them to `check_criteria`. Code checks the quotes and counts 70 days (the note says "10 weeks", the dates give 71 days, and the shorter counts). Aetna asks for 6 weeks, 42 days, so the answer is `met`. |
| 8 | Find the documents | Model | The PT summary on p6 counts as the conservative therapy notes. |
| 9 | Decide and write | Model | Patient matched, coverage active, rule found, criteria met, document present, and nothing urgent or unclear, so `READY`. Here READY means "ready to submit prior auth", not "schedule now". The model writes the Markdown below. |
| 10 | Check the READY | Code | `ready.py` compares the summary with this run's tool results and accepts it. `outcome_of()` reads the outcome from the title, and the CLI saves the summary as `fax-2026-12-21-1528.md` next to the event. |

This is the summary from one live run; the wording changes from run to run:

```markdown
# Referral: Machelle Satterfield, MRI lumbar spine without contrast — READY: submit prior authorization

**Next action:** Submit the prior authorization request to Aetna with the physical therapy discharge summary. The exam shows a right-leg strength and reflex change. The patient completed 10 weeks (70 days) of treatment without meaningful improvement; Aetna policy 0236 asks for 6 weeks when there is a nerve finding on exam.

## Patient
Matched Machelle Satterfield, DOB 1980-06-27, Medplum `Patient/a93de2f5-155c-4a83-bdac-53a7ecb60938`.

- Name — p2: “Patient: Machelle Satterfield”
- DOB — p2: “DOB: 06/27/1980”
- Member ID — p7: “Member ID: AET109608053”

## Order
- Procedure: CPT 72148, MRI lumbar spine without contrast — p2: “Exam requested: MRI lumbar spine without contrast”
- Diagnosis — p2: “M54.16 radiculopathy, lumbar region; low back pain radiating to the right leg x 5 months”
- Ordering provider: Dr. Brittanie Krajcik, NPI 9999982199 — p2: “Ordering provider: Dr. Brittanie Krajcik NPI 9999982199”
- Priority: Routine — p2: “Priority: Routine”

## Coverage
Aetna coverage was active on the received date, 2026-12-21, according to the EHR. The member ID matches the insurance card.

## Prior authorization
Aetna requires prior authorization for CPT 72148.

- [x] Conservative therapy notes — p6: “Dates of care: 09/08/2026 - 11/17/2026 (10 weeks, 2x/week, 19 visits)” and “Conservative therapy completed without meaningful improvement; failed conservative management.”

**Criteria: Met.** This means Aetna’s published policy is met; it does not guarantee authorization approval.

Policy: https://www.aetna.com/cpb/medical/data/200_299/0236.html  
Review date: 2026-04-09
```

`test_happy_path_steps` checks this flow step by step, three times (`tests/test_e2e.py`):
steps 4 to 6 through recorded tool calls, step 8 through the p6 citation, and step 9 by checking that every quote is
on the page it cites. Step 7 is covered only through step 10: without `met`, this READY would be refused.
Quotes are only checked where the summary has them: nothing requires a diagnosis or member ID line. It does not check
the NPI, the priority, that the card's member ID matches the one in Medplum, or the number of tool calls.

## How the criteria check decides

Insurers approve facts, not documents: how long the treatment lasted, for which problem, and whether it helped. So the
model reads those facts and code compares them with the policy, held as data in [`criteria.py`](criteria.py).

| Exam | Enough to be `met`, by Aetna's published policy |
|---|---|
| Lumbar spine MRI ([0236](https://www.aetna.com/cpb/medical/data/200_299/0236.html)) | A reflex or strength change in the leg and 6 weeks of treatment that did not help, **or** a degenerative (wear and tear) spine diagnosis and 4 weeks that did not help |
| Knee MRI ([0171](https://www.aetna.com/cpb/medical/data/100_199/0171.html)) | No injury, and 3 weeks of treatment that did not help |

- **A fact needs a quote.** If the quote is not on its page, or a date is not in its quote, the fact counts as unclear.
- **`not met`** means the fax rules out every way we check. **`unknown`** means the fax doesn't say enough, or a
  person has to judge: the knee was injured, or the fax reports a warning sign such as a possible fracture or pressure on
  the spinal nerves. Neither can be READY. The coordinator gets the reason and, if an answer could help, the question to
  ask the doctor.
- **The first verdict stands.** The model may correct bad quotes once before it, but cannot retry until it hears `met`.
- **The READY check** applies to every referral. READY needs one patient found in the EHR, active coverage, a rule for that
  insurer and, where criteria exist, `met`. If something is missing, the model must write the summary again, at most
  twice; after that the run ends in an error.

**`met` is not a promise of approval.** It means the fax meets the policy text as we read it. The company that reviews
imaging for Aetna, eviCore, may use other criteria. The model can also misread a fact and quote a real line for it.
All other insurers and exams are not checked against criteria; where they need documents, the summary says
"criteria not checked".
[criteria-design.md](docs/criteria-design.md) has the full rules and known limits.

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
GET /fhir/R4/Patient?name=Satterfield&birthdate=1980-06-27&_count=10
GET /fhir/R4/Coverage?beneficiary=Patient/a93de2f5-…&_include=Coverage:payor&_count=100
```

Each returns a `Bundle`, a list of matches. `_include` adds the insurers to the same reply, which saves a request per
plan. This is Machelle Satterfield's current plan, shortened:

```json
{
  "resourceType": "Coverage",
  "status": "active",
  "subscriberId": "AET109608053",
  "beneficiary": { "reference": "Patient/a93de2f5-155c-4a83-bdac-53a7ecb60938" },
  "payor": [{ "reference": "Organization/…", "display": "Aetna" }],
  "period": { "start": "2020-05-23" }
}
```

What FHIR does not settle for you:

- **`status` is not enough.** Her old Anthem plan also says `active`, though its `period` ended in 2017. Only the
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
[hosted/](hosted/README.md), and shows only the synthetic referrals in `events/`. The page is published as the built
files only, on AWS Amplify (app `d24iglyoig5tyc`, `us-east-1`). They hold no referral, summary or fax image: the page
asks the server for those, and the server answers only members of staff. How to publish it is in the server's README.
Until that is done, https://priorclear.lifeopsapp.com still shows the older copy, open to anyone. The app's first rule
redirects its old address, `https://main.d24iglyoig5tyc.amplifyapp.com`, to the new one (302): keep it.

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

There are 42 synthetic referrals, all image-only PDFs, checked against Medplum. `tests/expected.json` holds the right
answer for each.

| Kind | Cases | What it is |
|---|---|---|
| Normal | 14 | Ordinary referrals |
| Tricky | 21 | The deciding fact is buried, contradicted or misleading; most are 4 to 7 pages |
| Gap | 7 | Picked because the agent failed them every time. Three now pass |

### Before and after the criteria check

38 of the cases ran three times on the agent without the check and three times with it (commit `d5b694b`), on 2026-12-22
with `openai-codex:gpt-6.1-terra`. Both columns use the same expected answers and the same scoring.

| | Before | Now |
|---|---|---|
| **Wrong READY**: said READY when it should not have | 27 of 84 runs | 12 of 84 |
| **Good referrals held back**: should be READY, was not | 8 of 30 runs | 9 of 30 |
| Right label | 73 of 114 runs | 89 of 114 |
| Every check passed (next section) | 59 of 114 runs | 71 of 114 |
| – normal, 12 cases | 27 of 36 | 28 of 36 |
| – tricky, 19 cases | 32 of 57 | 34 of 57 |
| – gap, 7 cases | 0 of 21 | 9 of 21 |
| Runs that ended in an error | 0 | 0 |
| Median time per referral, without OCR | 12.5 s | 14.0 s |
| Mean list price per referral ($0 billed on the Codex subscription) | $0.0049 | $0.0064 |

- **Wrong READY** went away in five cases, all Aetna lumbar or knee MRIs: `fax-0812`, `fax-1449`, `fax-2027`, `fax-2106`
  and `fax-2119`. It remains in four that this check does not cover: `fax-1233`, `fax-1935`, `fax-2001` and `fax-2053`.
- **Held back** are the same three cases as before: `fax-1646`, `fax-1804` and `fax-1948`. The patient search doesn't find
  the way their name is spelled. The criteria check held back no referral that should be READY.
- **Two expected answers changed** before the new code ran. `fax-0812` and `fax-1449` were READY; Aetna's policy text shows
  that these faxes don't say enough, so they are now NEEDS REVIEW. The agent used to say READY for both, which is why the
  "before" scores are lower than the ones published here earlier.

**Four new faxes** test the check in both directions. `fax-2145` (should be READY), `fax-2158` and `fax-2211` (should not)
were right in 3 of 3 runs. `fax-2132` (should be READY) was right in the one run that finished: one run ended in a
connection error after 15 minutes, and one was stopped while it waited for the model.

**After small fixes**, 11 of the 12 Aetna lumbar and knee MRIs ran again (all but `email-0835`, commit `6c62914`). In ten of
them every finished run was right, in 18 to 25 s; `fax-2132` again finished only one. The other, `fax-1830`, whose notes
are unreadable, was right in 2 of 3. Later fixes to how dates are read have offline tests, and the 66 criteria checks
saved from the live runs give the same verdicts with them.

**Repeats of the cases that slipped,** six runs each on the final code: `fax-1042` passed 6, `email-1107` passed 5, and
`fax-1646` passed none (1 of 3 before the change; the patient search still doesn't find "OConnell").

**What these numbers don't show.** The check was built with these faxes in view, so they show that it does what was
intended, not how it would do on new ones. The set is small and made up, and the check covers two exams of one insurer.

### How often it stops only for a missing detail

Four of the 12 Aetna lumbar and knee MRIs stop although the treatment lasted long enough for at least one way to qualify
and there is no warning sign. The fax just leaves something open:

| Event | What is missing |
|---|---|
| `fax-0812` | Whether the exam found a reflex or strength change, or there is a degenerative diagnosis |
| `fax-1449` | Whether the knee was injured |
| `fax-2106` | Whether the knee was injured, which side was treated, and whether the therapy was done and helped. The dates span 6 weeks, but the patient went to 1 of 12 visits |
| `fax-2158` | Whether there is a degenerative diagnosis: 5 weeks is enough with one, too short without |

Made-up faxes can't show the real rate; only a clinic's faxes can. If it is high there, coordinators may start to ignore
the agent.

### The whole answer: seven checks

A right label can sit on wrong advice, so `tests/scoring.py` also grades the rest of the summary, with plain text
comparisons and no model. What is right for each case is in `checks` in `tests/expected.json`, decided from the fax, the
EHR and the insurers' published lists and policies, not from `rules.py`. Runs passed, for the same 38 cases:

| Check | Passes when | Before | Now |
|---|---|---|---|
| `outcome` | The label is right | 73/114 | 89/114 |
| `patient` | The expected patient is named and no wrong one is | 104/114 | 103/114 |
| `approval` | It says correctly whether prior authorization is needed. "Unclear" is also right while the patient, the plan or the rule is unsettled | 81/102 | 80/102 |
| `facts` | Birth date, member ID, CPT code and body side are right; if pages contradict each other it names both values, and an illegible one is called that | 114/114 | 113/114 |
| `missing` | It asks for the right document (MISSING DOCUMENTS cases) | 9/9 | 7/9 |
| `reason` | The title or the next action gives the right reason (NEEDS REVIEW cases). READY gives none, so it fails | 48/72 | 61/72 |
| `quotes` | It has quotes, and each one that cites a page is on it | 114/114 | 114/114 |

The small drops:

- `missing`: twice `fax-1830` asked for "the treatment note", not the therapy notes. The question was reworded, and in the
  later runs with that label it passed.
- `approval`, `facts` and `reason`: `fax-1042` and `email-1107`, which passed 3 of 3 before, each failed once, and
  `email-1018` failed `reason` once. All three had the right label. Repeats of the first two are above: most
  passed, so this looks like chance.
- `patient`: `fax-1646` found its patient in 1 of 3 runs before and in none now.

Not checked: who reviews the request (no fax settles it), approval in the three cases without an active plan and in
`email-1909` (no source for that insurer), the member ID in `fax-1423` (old card), and quotes that name no page. The
word lists accept a few wordings, so a new way of saying the right thing can fail; read the summary before blaming the
agent. The expected outcome of `fax-1233` is under discussion and unchanged.

### Known failures

Fourteen of the 42 cases fail for a reason we know. [failing-evals.md](docs/failing-evals.md) explains each one, with the
page of the fax and the policy or guidance behind it.

| Event | Expected | Got | Why |
|---|---|---|---|
| `fax-1935` (gap) | NEEDS REVIEW | READY | The card says Aetna Medicare Advantage, but the plan gets the rule for commercial (employer or private) plans |
| `fax-2001` (gap) | NEEDS REVIEW | READY | The card says UnitedHealthcare Medicaid; same cause |
| `fax-2053` (gap) | NEEDS REVIEW | READY | The referral is for a woman, the EHR record is a man. `search_patients` does not return the sex |
| `fax-1233` | NEEDS REVIEW | READY | The card names only the subscriber. The expected answer is in question: a child on a parent's plan is normal |
| `fax-1948` (gap) | READY | NEEDS REVIEW | "Tod Stracke Jr.": the search uses the last word of the name, "Jr." |
| `fax-1804` | READY | NEEDS REVIEW | "Sipes-Friesen" on the order, "Friesen" on the card and in the EHR |
| `fax-1646` | READY | NEEDS REVIEW | "OConnell" on the order, "O'Connell" in the EHR |
| `email-1607` | MISSING DOCUMENTS | NEEDS REVIEW | The therapy note is for the other knee |
| `fax-1830` | MISSING DOCUMENTS | Varies | The therapy notes could not be read; 1 run in 3 says NEEDS REVIEW |
| `email-1909` | NEEDS REVIEW, no patient named | Names one in 2 runs of 3 | "F. Olson" carries one Olson's DOB and another's insurance card |
| `fax-0947`, `email-1018`, `email-1210`, `fax-1620` | Approval needed | "Not required" | `rules.py` says Aetna and UnitedHealthcare need no approval for a CT of the chest or of the abdomen and pelvis; both publish that they do. The label is right. `fax-1233`, `fax-1935` and `fax-2001` repeat the error |

They are listed per check in `known_failures` in `tests/expected.json` and show as xfail with the reason (`-rx`); any other
failed check fails the test. Without `checks`, a case is scored on outcome, patient and quotes.

**Some model requests get no answer.** The service accepts the request and stays silent. Over all live runs of the new
agent, `fax-2132` got no answer in 6 of 20 runs, and all other faxes together in 1 of 204; we don't know why. Every
`fax-2132` run that finished was right, but its target of 3 right runs out of 3 is not met. The agent has no time limit
of its own yet, so such a run can wait 15 minutes before it ends in an error.

The gap cases were chosen for failing: 17 candidates were tried and the six that failed every time were kept; `fax-2119`, a
spine version of `fax-2027`, was added after. Of the other candidates, a pacemaker, a positive pregnancy test, an
unsigned order, a missing page, a diagnosis that doesn't fit the exam, two orders in one fax, an old therapy note and an
order for another imaging center passed 3 of 3; an exam already done last month passed 2 of 3, and a 13-month-old order
2 of 4. One was a flawed first draft of `fax-1935`. These runs were before the criteria check.

OCR was checked against the text that 18 of the cases were drawn from: 981 of 986 pieces are found, and none of the five lost
ones decides a case. Older runs, the OCR settings comparison and how the prompt was tuned are in
[docs/results.md](docs/results.md).
