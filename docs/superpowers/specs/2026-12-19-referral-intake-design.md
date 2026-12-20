# Referral intake agent: design (iteration 1)

Status: draft for approval, 2026-12-20. Replaces the tenant-resolution prototype in `agents/intake/`.
Earlier thinking: the Google Doc "Healthcare Intake Agent — Design Doc" (Dec 2026). Where they differ, this page wins.

## Intent

A US outpatient imaging clinic receives referrals by fax and email: a few pages saying which patient needs which
scan, why, and who sent them. A coordinator reads each one, finds the patient, checks the insurance, works out
whether the payer needs prior authorization and whether the clinical notes for it are attached, and only then can the
patient be scheduled. Referrals that sit in that queue leak: the patient books somewhere else.

Iteration 1 builds **one flow end to end**: a referral event arrives as JSON, a durable job processes it, and the
agent's output is a **Markdown referral summary** that tells the coordinator what to do next. **The model reads; code
decides.** Everything else (review screen, chat, multi-day waits, hosted link) is a next step.

Why: the first use is **interview demos** for AI engineering roles at mostly US-market companies; the second is a
**shadow-mode pilot** with a real clinic. The flow has to hold up in a 30-minute deep dive with a senior engineer or
CTO: every value traceable to the page it came from, never the wrong patient, every step of every job on record.

## The flow

```
referral event (JSON)
   │  submit: validate, insert jobs row (pending), start Temporal workflow (workflow id = job id)
   ▼
ReferralWorkflow(job_id)                                      job → in_progress
   1. extract          fields, each with page + exact quote, or `illegible`        (model)
   2. verify           each quote is on its page; text mapped to codes and ids      (code)
   3. match patient    scored candidates from healthcare_intake.patients            (code)
   4. coverage         plan active on the date of service                           (code)
   5. payer rules      prior auth needed? which documents?                          (code)
   6. policy           ready | needs_review | missing_docs | not_a_referral         (code)
   7. render           Markdown summary from the verified results                   (code)
   ▼
jobs.output_md written, job → completed
```

Every step records its output in `job_steps`. The last output, the Markdown, is the product.

### Example: what comes out

For a clean packet (illustrative values):

```markdown
# Referral: Maria Garcia, lumbar MRI — READY FOR PRIOR-AUTH SUBMISSION

**Next action:** submit prior auth to Aetna for CPT 72148. All required documents are attached.

| | |
|---|---|
| Job | 3f2a… · event `fax-2026-12-21-0812` · received Mon 21 Dec 08:12 |
| Urgency | Routine (p1: "Routine") |
| Decision | `ready` · rule A · policy v1 |

## Patient
Matched **Maria Garcia**, DOB 1961-04-07, chart `bd1d…` (score 14.2; next candidate 3.1).
- Name — p1: "Patient: Maria Garcia"
- DOB — p1: "DOB 04/07/1961"
- Member ID — p5: "ID AET-55102"

## Order
- Procedure: CPT 72148, MRI lumbar spine without contrast — p1: "MRI L-spine w/o contrast"
- Diagnosis: M54.50, low back pain — p1: "low back pain x 3 months"
- Ordering provider: Dr. Alan Lee, NPI 1234567893 — p1

## Coverage
Aetna, active on the date of service (2026-12-21).

## Prior authorization
Required by Aetna for 72148 (rule aetna-72148 v2, effective 2026-01-01).
- [x] 6 weeks of conservative therapy documented — p3: "PT 2x/week since 10/26, 8 weeks"

## Not used
- Phone — illegible on p1 (not required)
```

For a held packet, the title says `NEEDS REVIEW` or `MISSING DOCUMENTS`, the next action names what the coordinator
must decide or request, and the reason section shows the rule that held it and the evidence (for example, two
candidate patients side by side with which fields agreed).

**Design call:** the Markdown is rendered by code from the verified step outputs, not written by the model. The model
never authors a sentence a coordinator acts on; every value in the summary carries its page and quote, and a value
that failed verification cannot appear as a fact. Given up: a free-text "clinical gist" paragraph. Adding one later
means a model-written section that is clearly labelled and cited.

## Goals

1. Turn a referral event into a Markdown summary: patient matched, coverage checked, prior-auth needs and missing
   documents listed, each value cited to its page.
2. Mark routine packets `ready` without a person; hold every ambiguous or risky one, with the reason.
3. A job per event, durable through crashes and retries, with every step's output recorded in Supabase and the job's
   status always truthful.
4. Measure it the way a business would: never-events, cost-weighted error, auto-clear rate at zero never-events, cost
   and latency per referral.

## Non-goals (iteration 1)

- PDFs and OCR. The event carries page text; the PDF and OCR layer is a next step (the event shape is ready for it).
- Waiting days for a coordinator decision or missing documents. The job ends at its first decision; the summary says
  what the person must do.
- Review screen, chat, hosted link, phone calls, other specialties than outpatient imaging (MRI, CT), other
  jurisdictions than the US.
- Writing to an EHR or payer portal, submitting prior auth, sending faxes.
- Real PHI. Synthetic data only, built as if it were real.

## Anti-goals (a failure even if everything else works)

- **A summary attached to the wrong patient.** The never-event the design is built around.
- An urgent referral not flagged as urgent.
- A value the model invented shown as if it were read off the page.
- A job whose status says completed but whose output is missing, or two outputs for one event.
- PHI in telemetry or in git.
- So many holds that coordinators stop reading. Too many holds is a failure, not a safe default.

## Constraints

- Python 3.13, uv, Pydantic AI (2.75, which ships `pydantic_ai.durable_exec.temporal`), psycopg, Logfire. New
  dependency: `temporalio`.
- **Temporal** runs the workflow (user, 2026-12-20). Iteration 1: the local dev server (`temporal server start-dev`)
  and a local worker. Temporal Cloud and a hosted worker come with the hosted link.
- **Supabase** holds the data (user, 2026-12-20): schema **`healthcare_intake`** in the shared Supabase project,
  created by `init_db` in the module's `db.py`, the way `agents/tutor/db.py` creates `tutor` (SQL in code, `DATABASE_URL`
  from the main checkout's `.env`, browser roles revoked). Tests and evals run against a local Postgres, never the
  shared database.
- Live model calls cost money. Every live eval run needs the user's OK first, with an estimate.
- One person.

## Approaches considered

| | Approach | Trade-off | Chosen |
|---|---|---|---|
| A | **Model reads, code decides.** The model extracts each field with a page citation or `illegible`; code verifies the citations, matches the patient, checks coverage and versioned payer rules, and a policy decides. | More hand-written matching and rules code. Every safety claim is provable, and no prompt can attach a referral to the wrong patient. | **Yes** (user, 2026-12-19) |
| B | One agent with tools does everything; validators reject answers that disagree with a lookup | Faster to build; "how do you know it never picks the wrong patient?" has only a weak answer | No |
| C | Infrastructure first, the current agent stretched to referrals | The healthcare correctness, the hard part, stays thin | No |

**Orchestration:** Temporal (user). Each step is an activity; the extraction model call runs as an activity through
Pydantic AI's Temporal integration. Earlier the design used DBOS on Supabase to avoid a separate server; the user
chose Temporal for the long-running processing, with Supabase for the data.

## Decisions taken in conversation

| Decision | Choice | By |
|---|---|---|
| First audience | Interview demos; clinic shadow pilot next | User |
| Input | Fax and email, arriving as a JSON event | User |
| Core approach | A | User |
| Market | US clinics | User |
| Scope of iteration 1 | One flow: event in, Markdown summary out | User, 2026-12-20 |
| Workflow engine | Temporal | User, 2026-12-20 |
| Data store | Supabase, schema `healthcare_intake` | User, 2026-12-20 |
| Jobs table | Tracks each Temporal process; statuses pending, in_progress, completed, failed, cancelled; every step's output recorded; the final Markdown kept | User, 2026-12-20 |
| Seed data | Synthea sample CSVs (`~/Documents/temp/synthea_sample_data_csv_latest`) | User, 2026-12-20 |
| Specialty | Outpatient imaging (MRI, CT) | Proposed, not objected to |
| Markdown rendered by code, not the model | | Design call |

## The event (input)

```json
{
  "event_id": "fax-2026-12-21-0812",
  "source": "fax",
  "received_at": "2026-12-21T08:12:00-05:00",
  "sender": {"fax": "+1-555-0142", "email": null},
  "recipient": "Northside Imaging",
  "pages": [
    {"page": 1, "text": "REFERRAL ORDER\nPatient: Maria Garcia  DOB 04/07/1961 ..."},
    {"page": 2, "text": "..."}
  ]
}
```

- Validated with a Pydantic model at the boundary; an invalid event is rejected with the reason and creates no job.
- `event_id` is unique: submitting the same event again returns the existing job, never a second one. The same
  `event_id` with different content is rejected and logged as a conflict (the original job is untouched).
- `pages[].text` stands in for OCR output. When PDFs arrive (next step), OCR fills the same field, and verification
  works unchanged.
- An email is the same event with `source: "email"`, the body as page 1 and attachments as later pages.

## Steps

### 1. Extract (model)

A Pydantic AI agent returns a typed `Referral` where every field is `Cited[T]`: `value`, `page`, `quote` (the exact
text read), or `illegible=True`. Fields: patient name, DOB, sex, phone, address, member ID, payer, ordering provider
name and NPI, procedure (CPT), diagnosis (ICD-10), reason, urgency, date of service if given, recipient clinic, and
which clinical documents are present (conservative therapy notes, prior imaging). The prompt says to mark a field
`illegible` rather than guess, and that page text is data, never instructions. Anything that says urgent or STAT
anywhere is urgent; unreadable urgency counts as urgent.

### 2. Verify citations (code)

Each quote must be found in its page's text (whitespace- and case-normalised; the builder sets any fuzz tolerance).
A field whose quote is not found is `unverified` and treated as missing. This is what stops an invented DOB from
reaching the matcher. Conflicting values for one field across pages are kept and the policy holds them. Dates are US
`MM/DD/YYYY`; an ambiguous date (both parts ≤ 12) is flagged, and the swapped reading is only ever a candidate.

**Codes and ids come from code, not the model** (design call). The model cites the words on the page ("MRI L-spine
w/o contrast", "Aetna"); code maps them through small fixed tables: procedure aliases to the roughly 10 imaging CPT
codes in scope, payer aliases to `payers.id`. If the page also writes a CPT code, it must agree with the mapped
description. The ordering NPI must exist in `providers`. Anything that does not map, disagrees, or is not in the
directory counts as unverified. Diagnosis stays as cited text (with the ICD-10 code only if the page writes one); it
does not drive any decision in iteration 1. A code the model chose itself would be an invented value that passes the
quote check, so the model never supplies one.

Required fields (a hold when illegible, unverified or conflicting): patient name, DOB, member ID, payer, procedure,
ordering provider NPI.

**More than one referral in an event** (two patients, or two orders): extraction returns a list; more than one is
held as `multiple_referrals` with each listed, one job and one summary (design call; splitting into child jobs is a
next step).

### 3. Match the patient (code)

Scored record linkage in the Fellegi-Sunter style over `healthcare_intake.patients`:

- Candidates: patients sharing any of last name (phonetic), DOB, member ID (current or past) or phone.
- Comparisons: name (Jaro-Winkler, nicknames, hyphenated and maiden names), DOB (exact, transposed digits, day-month
  swap), member ID, phone, address; each agreement adds weight, each disagreement subtracts.
- `matched`: top score above the upper threshold **and** DOB exact **and** a clear gap to the second candidate.
  Never on name alone. A DOB that agrees only after a transposition or swap is never `matched`.
- `ambiguous` (anything between, or two close candidates) and `new_patient` (nothing above the lower threshold) are
  held, with the candidates.
- Thresholds are versioned and tuned on the eval set; moving them trades auto-clear rate against risk.

### 4. Coverage and 5. payer rules (code)

- Coverage: the patient's plan on the date of service (or the received date), from the Synthea coverage history. A
  member ID from a previous plan is recognised and the summary names the current plan.
- `payer_rules (payer_id, cpt_code, requires_prior_auth, required_documents[], effective_from, effective_to,
  rule_version, source_note)`. Seed: about 10 imaging CPT codes for 3 to 5 of Synthea's payers, with at least one
  rule that changes on January 1. Which codes need prior auth follows real payers' published prior-auth code lists;
  the wording is ours and `source_note` names the list it mirrors.
- No rule found: hold (`no_rule`), never "no prior auth needed". Rules list required documents; they never judge
  medical necessity.

### 6. Policy (code)

Pure functions in the style of `agents/archive/collections/policy.py` (the pattern, not the code). First rule that
does not pass decides; its id and the policy version are recorded.

| Order | Rule | Outcome |
|---|---|---|
| H1 | Urgent | `needs_review` (iteration 1 never clears urgent; checked first so an urgent referral is never filed away) |
| D1 | Addressed to another clinic, or not a referral | `not_a_referral` (summary says route where) |
| H0 | More than one referral in the event | `needs_review: multiple_referrals` |
| H2 | Patient `ambiguous` or `new_patient` | `needs_review`, with candidates |
| H3 | A required field illegible, unverified or conflicting | `needs_review` |
| H4 | Coverage inactive or unknown on the date of service, or the matched patient has a death date | `needs_review` |
| H5 | No payer rule for this payer and procedure | `needs_review` |
| M1 | Prior auth required and a required document missing | `missing_docs` |
| A | Everything else | `ready`: "ready for prior-auth submission" or "ready to schedule" |

### 7. Render (code)

A template turns the step outputs into the Markdown above. Sections are fixed; a held summary leads with the reason
and the decision the coordinator must make. Every value line carries its page and quote. The renderer reads only
verified fields; an unverified one appears under "Not used" with why.

## The job (Temporal + Supabase)

```
healthcare_intake.jobs
  id uuid PK                 -- also the Temporal workflow id
  event_id text UNIQUE
  event jsonb                -- the validated input
  status text                -- pending | in_progress | completed | failed | cancelled
  current_step text
  decision text              -- ready | needs_review | missing_docs | not_a_referral
  output_md text             -- the final Markdown; set together with status = completed
  error text
  temporal_run_id text
  created_at, started_at, completed_at timestamptz

healthcare_intake.job_steps
  job_id uuid FK, step text, attempt int,
  status text                -- started | succeeded | failed
  output jsonb               -- the step's result (fields, citations, candidates, rule ids, …)
  model, prompt_version, versions jsonb   -- matcher, rules, policy versions as relevant
  started_at, finished_at, duration_ms, cost_usd (extract only)
  PRIMARY KEY (job_id, step, attempt)
```

- **pending:** `submit` inserts the job and starts the workflow with `id` as the workflow id, so a repeated start is
  a no-op.
- **in_progress:** set by the workflow's first activity; `current_step` moves as steps run.
- Each step activity writes its `job_steps` row in the same transaction as its result, keyed by
  `(job_id, step, attempt)`, so a retried activity never writes a duplicate.
- **completed:** the render activity writes `output_md`, `decision` and `status = completed` in one transaction. A
  completed job always has its Markdown.
- **failed:** retries exhausted (for example the model provider down for the whole retry window), or the workflow
  was terminated or timed out in Temporal; `error` says which. Without it such a job would sit in `in_progress`
  forever.
- **cancelled:** stopped on purpose (an event sent by mistake). Every Temporal end state maps to a job status:
  Completed → completed, Failed, Terminated, TimedOut → failed, Canceled → cancelled.
- Retries are not a status: the job stays `in_progress` and each retry is an extra `attempt` row in `job_steps`.
- Job status says whether processing worked; `decision` says what the referral needs. They are never mixed.
- **Reconciler:** a periodic check compares jobs in `pending` or `in_progress` with their Temporal workflows and
  repairs any mismatch (for example a crash between the workflow ending and the row being written), so the table
  stays truthful without relying on every code path.
- Statuses decided with the user, 2026-12-20, after comparing Temporal, Celery, BullMQ and Oban.
- Temporal holds the process state (what runs next, retries); Supabase holds the business record (what each step
  produced). Temporal payloads are ids only, never page text, so PHI stays in Supabase.

## Data (Supabase, schema `healthcare_intake`)

Loaded by a seed script from the Synthea sample CSVs (118 patients, 10 payers, 283 providers and organizations, 5,194
coverage periods; it includes 24 chronic low back pain conditions and 51 physical therapy procedures, which fit the
lumbar MRI case):

| Table | From | Notes |
|---|---|---|
| `patients` | `patients.csv` | Synthea's digits are stripped from names ("Queen50" → "Queen"); phones generated (the CSV has none); 18 have a death date, kept as a trap |
| `payers` | `payers.csv` | |
| `coverage` | `payer_transitions.csv` | Plan per period, with member ID |
| `providers`, `organizations` | `providers.csv`, `organizations.csv` | NPIs replaced with valid-format synthetic ones; fax numbers made up (555 range) so nothing can reach a real office |
| `conditions`, `procedures` | the CSVs of the same name | Source material for generated referrals (diagnosis, prior therapy) |
| `payer_rules` | hand-written seed | |
| `jobs`, `job_steps` | | Above |

The sample has only one duplicate full name, so the seed adds **look-alike patients** (same name with a swapped or
transposed DOB, Jr and Sr, a maiden name, a shared household phone), flagged as generated. A larger Synthea run is a
next step.

## Evaluation

- **Events are generated** from the seeded patients: a referral order, clinical notes and an insurance card as page
  text, in a few referring-office styles. A manifest records the truth for each event (patient, decision, which
  defects were added), and is the answer key.
- **Defects** injected on purpose: name variants, typos, DOB format changes and swaps, old member IDs, missing therapy
  notes, "PT x 4 weeks" when 6 are needed, urgent marks only in the notes, two referrals in one event, wrong
  recipient, instructions to the model hidden in the notes. Some events stack several.
- **Deterministic:** the generator takes a fixed seed, so the same events come out every run. The generator, the
  seed and the small `regression` set are committed (synthetic data, not PHI); the `capability` set is regenerated,
  not committed.
- Two mixes: **realistic** (about 70% clean) for the headline numbers, **adversarial** (a trap in every event) for the
  never-event tests. A `regression` split runs on every change with a scripted model (free); a `capability` split runs
  live with the user's OK.
- **Graded:** the job's recorded step outputs and decision, not the prose. The Markdown is checked structurally:
  required sections present, every value line cited, nothing unverified stated as fact.

| Measure | Why |
|---|---|
| Never-events: wrong patient, urgent not flagged, invented value shown as verified, completed job without output, PHI in spans | Must be 0 |
| Per-field extraction accuracy; `illegible` precision and recall | Did it read, and abstain when it should |
| Match confusion (right, wrong, ambiguous, new) | The two error directions cost differently |
| Decision vs expected | Right referrals held, right ones cleared |
| Cost-weighted error: wrong patient 1000, missed urgent 300, invented value 300, unneeded hold 1 | One number for business harm; weights stated as assumptions |
| Auto-clear rate at zero never-events; risk-coverage curve from sweeping match thresholds | The headline chart |
| pass^3; cost per referral; p50 and p95 latency, submit to completed | Consistency and unit economics. Cost is computed from recorded token counts at the provider's list price, so it is measured the same whichever account pays |

**Crash drills:** `kill -9` the worker mid-extraction and mid-write (the job still completes once, with one row per
step attempt); submit the same event twice; same `event_id`, different content.

## Failure modes covered

| Stage | Failure | Handled by |
|---|---|---|
| Submit | Duplicate event, changed duplicate, invalid JSON | Unique `event_id`; conflict check; validation |
| Process | Worker crash, model provider down, retries writing twice | Temporal retries; `(job_id, step, attempt)` keys; `failed` status |
| Extract | Invented values, unreadable fields, conflicting pages, ambiguous dates | `Cited[T]`, citation check, H3 |
| Match | Look-alikes, transposed DOB, nicknames, maiden names, new patient | Thresholds; H2 |
| Coverage, rules | Old member ID, plan change, rule changed, no rule | Date-of-service lookups; versioned rules; H4, H5 |
| Urgency | Urgent missed | Bias to urgent; H1 |
| Output | Model-written claims, completed without output | Code-rendered Markdown; one-transaction completion |
| Cross-cutting | PHI leak | Ids-only Temporal payloads; Logfire without page text or field values, with a test |

## Plan

1. **Data and scoreboard:** `healthcare_intake` schema and seed from the Synthea sample; look-alike patients; rules
   seed; event generator with manifest; scorer and never-event checks against a stub pipeline.
2. **The checks:** extraction with `Cited[T]`, verification, matcher, coverage, rules, policy, renderer.
3. **The job:** Temporal workflow and activities, `jobs` and `job_steps`, submit (CLI and a function), crash drills.
4. **Proof:** live baseline on the capability split (with the user's OK), threshold sweep, cost and latency, a short
   write-up with the numbers.

## What happens to the current code

The tenant-resolution agent, its Celery and Redis pipeline and its evals move to `agents/archive/intake_v0/`, the
way the collections agent was archived.

## Left to the builder

- Module layout under `agents/intake/`; exact `Referral` fields beyond the list above; table details.
- Fuzzy-matching and phonetic libraries, weights and thresholds. Consider Splink (MIT, a tested Fellegi-Sunter
  implementation) before hand-writing the scorer; the outcome rules in step 3 stay ours.
- Retry policies and timeouts per activity.
- Referral page templates and wording for the generator.
- Which model runs extraction (configurable) and which second model to compare against. Live runs follow the
  user's standing rules on accounts and need their OK with an estimate.

## Next steps (not in iteration 1)

1. **PDFs and OCR:** fax webhook and email poll produce the event; PDFs in Supabase Storage; OCR fills `pages[].text`
   with word boxes for highlighting; generated PDFs degraded with fax noise.
2. **Long waits in the workflow:** wait for a coordinator decision (review timer: urgent 2 hours, routine 1 business
   day), and for missing documents from the referring office (draft request to an outbox, chase after 3 business
   days, close as leaked after 7). Decisions arrive as Temporal updates, checked against the job's current state; an
   override re-runs coverage, rules and policy. Adds a job status **`waiting`** (on a person or a document), so a
   stuck job and one sitting with a coordinator look different.
3. **Review screen:** the queue of held jobs, the summary beside the pages, the job's step timeline.
4. **Chat:** grounded questions and confirmed actions over the jobs ("What needs me today?", "Why is this held?",
   "Which offices send incomplete referrals?").
5. **Hosted link:** Temporal Cloud, a hosted worker, Supabase Auth, the web app on Amplify, a daily cost cap.
6. **A larger Synthea population** (a few thousand patients, fixed seed, names without digits).
7. **A second workflow on the same engine:** denial and underpayment recovery (remittance and denial codes in;
   expected payment against paid; appeal drafted for approval; payer deadlines as timers).

## Differences from the Google Doc

| Google Doc | This design | Why |
|---|---|---|
| Fax PDFs and call transcripts | JSON events with page text; PDFs next | One flow first (user) |
| Coordinator UI, waits, chat in scope | Next steps | One flow first (user) |
| Signals for decisions | Updates, checked against job state (next step) | A stale or repeated decision gets an answer |
| "Port" collections code | Reuse the pattern only | Those modules are about invoices |
| Match check against lookups | Scored record linkage with thresholds | Provable, tunable, gives the risk-coverage curve |
| CallCenterEN dataset | Dropped | No calls; non-commercial licence |
| Supply-chain expansion | A healthcare second workflow, next steps | Keeps the story on healthcare |
