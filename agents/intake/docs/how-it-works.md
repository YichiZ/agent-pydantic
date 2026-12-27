# How the intake agent works

The details behind the [README](../README.md): one referral step by step, the criteria check, FHIR and tracing.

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

The happy path is [`events/fax-2026-12-21-1528.pdf`](../events/fax-2026-12-21-1528.pdf): Machelle Satterfield, an Aetna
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
model reads those facts and code compares them with the policy, held as data in [`criteria.py`](../criteria.py).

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
[criteria-design.md](criteria-design.md) has the full rules and known limits.

## How it uses FHIR

[FHIR](https://hl7.org/fhir/R4/) (Fast Healthcare Interoperability Resources) is the standard API for health records:
JSON records called *resources*, each with its own URL, linked by references and searched over REST. US rules require
certified EHRs to offer it, so an agent that speaks FHIR is not tied to one vendor. On your machine the EHR is a local
[Medplum](https://www.medplum.com) server (FHIR R4) holding synthetic Synthea patients.

The agent reads three kinds of resource and writes none:

| Resource | What it answers | Fields used |
|---|---|---|
| `Patient` | Who is this? | `id`, `name`, `birthDate`, `deceasedDateTime` or `deceasedBoolean` |
| `Coverage` | Which plans have they had, and when? | `beneficiary` (the patient), `payor` (the insurer), `subscriberId` (the member ID on the card), `status`, `period` |
| `Organization` | What is the insurer called? | `name` |

Two searches cover it, both in [`medplum.py`](../medplum.py):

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
- **Prior-auth rules are not in the EHR.** They come from the table in [`rules.py`](../rules.py).

The tools hand the model a few plain fields, not raw FHIR, which keeps the prompt small. Access uses OAuth2 client
credentials. The same two searches run against two servers: the local Medplum, and the hosted app's
[Google Cloud Healthcare API store](../../../providers/google_fhir/README.md), which holds a copy of the same patients. An EHR
vendor's own FHIR API should need a new base URL and login, plus checks for its own search limits; none has been tried. A later step can write back: a `ServiceRequest` for the order, a `Task` for the coordinator and
a `DocumentReference` for the fax.

## Observability

Each event runs inside one Logfire span, `intake {event_id}`, with the model calls, each tool call and its result,
and each Medplum request beneath it: prompt, tool calls, FHIR searches, summary, tokens and cost. Content is
recorded in full because the data is synthetic.

The e2e tests trace the same way. Each case is one more span, `e2e {file}`, around the event's span, with `kind`
(normal, tricky or gap), `expected`, `outcome`, `aligned` and `failed`, the checks that failed. In Logfire,
`aligned = false` lists the cases that missed the outcome.
