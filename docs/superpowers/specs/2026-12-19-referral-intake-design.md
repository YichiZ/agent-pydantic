# Referral intake agent: design

Status: draft for approval, revised 2026-12-20 (Medplum as the EHR). Replaces the tenant-resolution prototype in `agents/intake/`.
Earlier thinking: the Google Doc "Healthcare Intake Agent — Design Doc" (Dec 2026). Where they differ, this page wins.

## Intent

A US outpatient imaging clinic receives referrals by fax and email: a few pages saying which patient needs which
scan, why, and who sent them. A coordinator reads each one, finds the patient, checks the insurance, works out
whether the payer needs prior authorization and whether the clinical notes for it are attached, and only then can the
patient be scheduled. Referrals that sit in that queue leak: the patient books somewhere else.

The goal is a flagship project for **interview demos** (AI engineering roles at mostly US-market companies), and
later a **shadow-mode pilot** with a real clinic. **The model reads; code decides.**

**How we get there (user, 2026-12-20): start as simple as possible and harden one iteration at a time.** Iteration 1
is the happy path end to end. Each later iteration takes on one group of failure modes, so every step of the story
("here is what broke, here is how I fixed it, here is the number that proves it") is real.

## Two inputs, one core (user, 2026-12-20)

The finished system has two inputs, both on top of the same core:

```
PDF  ─► pdf_to_event() ─► event JSON ─► workflow ─► jobs, job_steps, output_md
                                                         ▲
chat ─► read-only tools (find a job, show its summary, list held jobs, find a patient)
```

- **PDF** brings referrals in: a fax or emailed PDF becomes the same JSON event the core takes.
- **Chat** gets information out: a coordinator asks ("Why is the Garcia referral held?", "What needs me today?") and a
  second Pydantic AI agent answers only from the tables, citing the job and the page quote it read.

Neither is in iteration 1. Iteration 1 builds the core they share, with JSON events as the stand-in input.

## Where the data lives (user, 2026-12-20)

```
                 ┌──────────────────────────────┐
  FHIR R4 REST   │ Medplum (hosted, free tier)  │  the clinic's EHR, played by Medplum:
 ◄──────────────►│ Patient, Coverage,           │  patients, insurance, practitioners,
 (read in iter 1)│ Practitioner, Organization   │  loaded from Synthea FHIR bundles
                 └──────────────────────────────┘
 workflow ───────►┌──────────────────────────────┐
  (psycopg)      │ Supabase, healthcare_intake  │  our system: jobs, job_steps,
                 │ jobs, job_steps, payer_rules │  payer rules
                 └──────────────────────────────┘
```

- **Medplum is the clinic's EHR.** It holds what an EHR holds (patients, their coverage, practitioners and payer
  organizations) and the agent reaches it only through FHIR R4, the standard Epic and Athena expose. For the pilot,
  Medplum is swapped for the clinic's own FHIR endpoint; the agent's code does not change shape.
- **Supabase holds our system:** the jobs that track each Temporal process, every step's output, and the payer rules
  (our business knowledge, not the EHR's).
- Access to Medplum: plain FHIR REST (`https://api.medplum.com/fhir/R4`) with `httpx` and OAuth2 client credentials
  from a Medplum ClientApplication (`MEDPLUM_CLIENT_ID`, `MEDPLUM_CLIENT_SECRET` in the main checkout's `.env`).
  Medplum has no Python SDK; a small client module wraps token refresh and the few searches the steps need.
- **Iteration 1 only reads from Medplum.** Writing results back (a ServiceRequest for the referral, a Task for
  review) is a later iteration.

## Iteration 1: the simplest flow that works

```
referral event (JSON)
   │  submit: validate, insert jobs row (pending), start Temporal workflow (workflow id = job id)
   ▼
ReferralWorkflow(job_id)                                   job → in_progress
   1. extract      fields, each with page + quote                     (model)
   2. match        find the patient                                   (code)
   3. coverage     active plan on the received date                   (code)
   4. rules        prior auth needed? which documents?                (code)
   5. decide       ready | needs_review | missing_docs                (code)
   6. render       Markdown summary                                   (code)
   ▼
jobs.output_md written, job → completed
```

Every step writes its output to `job_steps`. The last output, the Markdown, is the product.

### The event (input)

```json
{
  "event_id": "fax-2026-12-21-0812",
  "source": "fax",
  "received_at": "2026-12-21T08:12:00-05:00",
  "sender": {"fax": "+1-555-0142", "email": null},
  "recipient": "Northside Imaging",
  "pages": [
    {"page": 1, "text": "REFERRAL ORDER\nPatient: Maria Garcia  DOB: 04/07/1961 ..."},
    {"page": 2, "text": "..."}
  ]
}
```

Validated with a Pydantic model; an invalid event is rejected and creates no job. `pages[].text` stands in for OCR
output. An email is the same event with `source: "email"`.

### The steps

1. **Extract (model).** A Pydantic AI agent returns a typed `Referral`: patient name, DOB, member ID, payer,
   procedure as written, diagnosis, ordering provider and NPI, urgency, and which clinical documents are present
   (conservative therapy notes). Each field carries `page` and `quote`, or `illegible`. The prompt says to mark a
   field `illegible` rather than guess. It runs as a plain Temporal activity that loads the pages by `job_id` and
   writes its result to `job_steps`, so Temporal only ever sees ids.
2. **Match (code).** A FHIR search in Medplum for patients with the referral's DOB (`Patient?birthdate=…`), then a
   close name match on the results (normalised, Jaro-Winkler above a threshold). Exactly one hit is `matched`; none
   or several is `needs_review`.
3. **Coverage (code).** A FHIR search for the matched patient's coverage (`Coverage?beneficiary=Patient/…`); the one
   whose period contains the received date, with its payer organization.
4. **Rules (code).** A small alias table in code maps the procedure as written to a CPT code ("MRI L-spine w/o
   contrast" → 72148). `payer_rules (payer_name, cpt_code, requires_prior_auth, required_documents[])` in Supabase
   says whether prior auth is needed and which documents it needs; the payer is the coverage's payer organization.
5. **Decide (code).** First match wins:

   | Rule | Decision |
   |---|---|
   | Urgent | `needs_review` |
   | Patient not matched, a required field illegible, no active coverage, no rule, procedure not in the alias table | `needs_review` (the reason says which) |
   | Prior auth needed and a required document missing | `missing_docs` |
   | Otherwise | `ready` ("submit prior auth" or "schedule") |

6. **Render (code).** A template turns the step outputs into Markdown. The model never writes the summary.

### Example output

```markdown
# Referral: Maria Garcia, lumbar MRI — READY: SUBMIT PRIOR AUTH

**Next action:** submit prior auth to Aetna for CPT 72148. All required documents are attached.

| | |
|---|---|
| Job | 3f2a… · event `fax-2026-12-21-0812` · received Mon 21 Dec 08:12 |
| Urgency | Routine — p1: "Priority: Routine" |
| Decision | `ready` |

## Patient
Matched **Maria Garcia**, DOB 1961-04-07, Medplum `Patient/bd1d…`.
- Name — p1: "Patient: Maria Garcia"
- DOB — p1: "DOB: 04/07/1961"
- Member ID — p5: "Member ID: AET-55102"

## Order
- Procedure: CPT 72148, MRI lumbar spine without contrast — p1: "Exam: MRI L-spine w/o contrast"
- Diagnosis — p1: "Dx: low back pain x 3 months"
- Ordering provider: Dr. Alan Lee, NPI 1234567893 — p1

## Coverage
Aetna, active on 2026-12-21.

## Prior authorization
Required by Aetna for 72148.
- [x] Conservative therapy notes — p3: "PT 2x/week since 10/26, 8 weeks"
```

### The job (Temporal + Supabase)

Schema **`healthcare_intake`** in the shared Supabase project, created by `init_db` the way `agents/tutor/db.py`
creates `tutor`. It holds `jobs`, `job_steps` and `payer_rules`; no patient data is copied into it, only what a step
recorded about the job (a step's output names the Medplum ids it used). Tests run against a local Postgres.

```
healthcare_intake.jobs
  id uuid PK                 -- also the Temporal workflow id
  event_id text UNIQUE
  event jsonb
  status text                -- pending | in_progress | completed | failed | cancelled
  current_step text
  decision text              -- ready | needs_review | missing_docs
  output_md text
  error text
  created_at, started_at, completed_at timestamptz

healthcare_intake.job_steps
  job_id uuid FK, step text, output jsonb,
  started_at, finished_at, cost_usd (extract only)
  PRIMARY KEY (job_id, step)
```

- **pending:** `submit` inserts the job and starts the workflow.
- **in_progress:** set by the first activity; `current_step` moves as steps run.
- **completed:** the render activity writes `output_md`, `decision` and `status` together.
- **failed / cancelled:** the workflow wraps its steps in try/except and a last activity records `failed` (with the
  error) or `cancelled`.
- Temporal's default activity retries handle a flaky model call.

### Data

- **EHR data in Medplum.** Synthea's FHIR R4 output for the same sample (the `synthea_sample_data_fhir_latest`
  download, or a Synthea run with a fixed seed), loaded into a Medplum project by a load script that posts each
  patient bundle as a FHIR transaction. The script strips Synthea's digits from names before upload and is safe to
  run twice (it checks for an existing patient by Synthea id first).
- **Check at load time:** Synthea's FHIR export may carry insurance inside its claims rather than as `Coverage`
  resources. If the bundles have no `Coverage`, the load script creates one per payer period (from the claims, or
  from the sample CSV's `payer_transitions.csv`), with the member ID and the payer `Organization`.
- **Ours, in Supabase:** `payer_rules`, hand-written: about 5 imaging CPT codes for 3 payers that have patients
  covered on the demo dates (Aetna, UnitedHealthcare, Medicare). The procedure alias table lives in code.
- **Tests never call Medplum.** Unit and workflow tests use a fake FHIR client returning recorded search results; one
  `services` test checks the real searches against the Medplum project.

### How we know it works

- About 10 hand-built events from seeded patients, each with its expected decision: clean, urgent, missing therapy
  notes, unknown patient, no prior auth needed.
- A test runs them through the workflow with a scripted model (free), checking the decision and that the Markdown
  has its sections.
- One live run of the same events (with the user's OK and a cost estimate first), recording accuracy, cost and
  latency per referral.

### What happens to the current code

The tenant-resolution agent, its Celery and Redis pipeline, its evals and its web app move to
`agents/archive/intake_v0/`.

### Left to the builder

Module layout, exact fields, the name-match threshold, the Markdown template, which model runs extraction, the
Medplum project name, and how the FHIR client caches its token.

## Later iterations: PDFs, viewer and chat, then one group of failure modes at a time

PDFs, then the viewer, then chat (user, 2026-12-20). After that, each iteration starts by adding the failing cases to the eval, shows
the failure, then fixes it. Order is a proposal.

1. **PDFs in.** A `pdf_to_event()` front step: store the PDF where an EHR keeps documents, as a Medplum `Binary`
   with a `DocumentReference`, keyed by its hash; text per page
   from the PDF's text layer (`pypdf`), or, for scanned pages and faxes, page image (PyMuPDF) through Tesseract OCR;
   build the same JSON event with a link to the stored file and submit it. Nothing after submit changes. OCR text,
   not the model, is what quotes are checked against. Test data: the generated referrals drawn as PDFs, some degraded
   with fax noise (Augraphy). New dependencies: PyMuPDF, `pytesseract`.
2. **See it: read-only viewer.** Job list, the pages with cited quotes highlighted, the summary, the step timeline.
   Vite and React in `web/intake/` over read-only FastAPI endpoints, like `web/tutor/`.
3. **Chat (read-only).** The second input. A Pydantic AI agent with a few read-only tools over `healthcare_intake`
   (find jobs by patient or status, get a job's summary and steps, list held jobs) plus one FHIR read tool for
   Medplum (look up a patient and their coverage). Every claim in
   an answer cites a job, and a page and quote where one exists; code rejects an answer that cites something no tool
   returned this turn. When the tables don't hold the answer, it says so. Page text read through a tool is data, never
   instructions. Actions (approve, request documents) wait for the long-waits iteration.
4. **Trust what was read.** Quote must be on its page; value parsed from the quote by code; quote label must fit the
   field; patient fields from one patient block (subscriber and family members are traps); code scans for urgent
   terms so injected text can't downgrade urgency; CPT and ICD-10 only from tables or as written, with contrast and
   laterality checked; NPI check digit; ICD-10 and a signed, dated order required for `ready`.
5. **Never the wrong patient.** Scored record linkage (Fellegi-Sunter, consider Splink); look-alike patients in the
   seed; transposed and swapped DOBs never auto-match; never match on member ID alone (dependents share it); clean
   new patients become "register new patient", near misses go to review; versioned thresholds.
6. **Real payer rules.** Line of business and benefit manager (eviCore, Carelon) in the rules; rules versioned by
   date with a January change; who owns the prior auth (on file, office getting it, we submit) as a `next_action`;
   red flags go to review; secondary insurance, workers' comp, auto and self-pay held; more than one referral in an
   event held; deceased patients held.
7. **Durable under failure.** Same event twice returns the same job (event hash for changed duplicates); safe start
   policies; steps that already succeeded aren't re-run or re-paid; guarded status transitions; reconciler on a
   Temporal Schedule; connection pool; no PHI in Temporal history or Logfire, with a test; crash drills (`kill -9`
   mid-step, terminated workflow, start failure); replay test.
8. **Write back to the EHR.** The referral as a FHIR `ServiceRequest` on the matched patient, linked to its
   `DocumentReference`; a held referral as a `Task` for the coordinator, with the reason. Write-backs are
   idempotent (a conditional create keyed by the job id), and the job records the Medplum ids it created.
9. **Measure it properly.** Event generator with a manifest answer key and injected defects; generator wording kept
   apart from the alias tables, held-out templates; 20 to 30 hand-written referrals; tune and test splits;
   never-events graded against the manifest with N and the upper bound; cost-weighted error; risk-coverage curve;
   pass^3; buyer numbers (coordinator minutes, share cleared, time to next action).

## Next steps beyond that

- Fax webhook and email poll feeding `pdf_to_event()`.
- Long waits: coordinator decisions and missing documents as Temporal updates, with a `waiting` status.
- Actions in the viewer and in chat, once jobs can wait for a person.
- Hosted link: Temporal Cloud, hosted worker, Supabase Auth, Amplify, a daily cost cap.
- A larger Synthea population.
- A second workflow on the same engine: denial and underpayment recovery.
- Before a shadow pilot: swap Medplum for the clinic's FHIR API (Epic or Athena, with SMART Backend Services auth);
  BAAs with every vendor that touches PHI (Medplum's free tier is for prototyping; a BAA needs a paid tier or
  self-hosting); a separate Supabase project; a column for the coordinator's actual decision.

## Approaches considered

| | Approach | Trade-off | Chosen |
|---|---|---|---|
| A | **Model reads, code decides.** The model extracts fields with citations; code matches, checks coverage and rules, and decides. | More hand-written code; every safety claim can be made provable step by step | **Yes** (user, 2026-12-19) |
| B | One agent with tools does everything | Faster to build; weak answer to "how do you know it never picks the wrong patient?" | No |
| C | Infrastructure first | The healthcare correctness stays thin | No |

**Data layer** (user, 2026-12-20):

| | Approach | Trade-off | Chosen |
|---|---|---|---|
| A | **Medplum plays the EHR; jobs in Supabase** | Two stores and a network call per lookup; each holds what it is for, and the pilot swaps one FHIR server for another | **Yes** |
| B | Medplum for everything, each job a FHIR `Task` | One store; drops the Supabase jobs table, step outputs squeezed into FHIR extensions | No |
| C | Synthea data in Supabase tables, no Medplum | Simplest to run; loses the "speaks FHIR, plugs into an EHR" story | No (the earlier plan) |

## Decisions taken in conversation

| Decision | Choice | By |
|---|---|---|
| First audience | Interview demos; clinic shadow pilot next | User |
| Input | Fax and email, arriving as a JSON event | User |
| Core approach | A | User |
| Market | US clinics | User |
| Workflow engine | Temporal | User, 2026-12-20 |
| Data store | EHR data in Medplum (hosted free tier, FHIR R4); jobs, step outputs and payer rules in Supabase, schema `healthcare_intake` | User, 2026-12-20 |
| Jobs table | Tracks each Temporal process; statuses pending, in_progress, completed, failed, cancelled; every step's output recorded; the final Markdown kept | User, 2026-12-20 |
| Seed data | Synthea FHIR bundles loaded into Medplum (replaces loading the CSVs into Supabase) | User, 2026-12-20 |
| Build order | Iteration 1 as simple as possible; then PDFs, viewer, chat; failure modes after | User, 2026-12-20 |
| Inputs | Two: PDF (referrals in) and chat (information out); not in iteration 1 | User, 2026-12-20 |
| Specialty | Outpatient imaging (MRI, CT) | Proposed, not objected to |
| Markdown rendered by code, not the model | | Design call |
| Iteration 1 reads from Medplum only; write-back is a later iteration | | Design call, to keep iteration 1 minimal |
| Viewer moved from iteration 1 to the first later iteration | | Design call, to keep iteration 1 minimal |
