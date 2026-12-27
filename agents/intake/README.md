# Referral intake agent

**Checks an imaging referral before the clinic asks for prior authorization, the insurer's approval for a scan.** It reads the
fax, finds the patient in the EHR, compares the referral with the insurer's rules, and shows staff what could get the request
refused.

[Try the page](https://priorclear.lifeopsapp.com) (sign-in for staff only) · [How it works](docs/how-it-works.md) · [Results](docs/results.md) · [Known failures](docs/failing-evals.md) · [Run it](#run-it) · [Roadmap](docs/roadmap.md)

> Every patient here is synthetic and nothing is sent to an insurer. This is not ready for real patient data
> ([why](#what-it-does-not-do-yet)).

![A faxed therapy note with the dates of care highlighted, next to the agent's summary that quotes them](docs/images/viewer.png)

## The problem

Many scans need prior authorization. The referral often arrives by fax, and somebody at
the imaging clinic has to work through it: who is this patient, is the plan active, does this insurer want approval for this
exam, and does the fax contain what the insurer will ask for?

The expensive mistakes look fine at first glance. In the picture above, Ethan King's back MRI comes **with** a therapy note,
so a checklist would pass it. The note covers **2 weeks**. For a case like his, Aetna's
[published policy](https://www.aetna.com/cpb/medical/data/200_299/0236.html) asks for 6. The agent stops it, says why, and
points to the line on page 3.

## What staff get

Each referral ends in one of three answers, with the next action and a quote from the fax for the facts behind it:

| Answer | Meaning |
|---|---|
| `READY` | Nothing found that should hold it. Take the next step, such as asking the insurer |
| `MISSING DOCUMENTS` | Ask the doctor's office for this specific document |
| `NEEDS REVIEW` | A person has to decide, and this is the open question |

**A person makes the decision.** Referrals that need one go to a shared work queue. Staff take one, see the fax beside the
summary, click a quote to find it on the page, and record what they decided and whether the agent was right.

![The work queue: possibly urgent referrals first, each with the question to settle](docs/images/queue.png)

## How it works

```mermaid
flowchart LR
    F[Fax or email PDF] --> O[OCR, page by page]
    O --> A{{One agent<br/>Pydantic AI}}
    A <-->|find the patient,<br/>check coverage| E[(EHR<br/>FHIR R4)]
    A <-->|is approval needed?<br/>are the criteria met?| R[Insurer rules<br/>in code]
    A --> G{READY check<br/>in code}
    G -->|not supported: rewrite| A
    G -->|accepted| S[Summary with quotes]
    S --> Q[Work queue<br/>a person decides]
```

- **The model reads, code decides where it can.** The model pulls facts out of messy pages. For Aetna's lumbar spine and knee
  MRI, code then counts the days and compares them with the insurer's policy.
- **The model can't talk its way to READY.** Code compares each `READY` with what the tools really returned: one patient found,
  active coverage, a rule for that insurer and, where we have them, criteria met. Otherwise it is refused.
- **A fact in the criteria check needs a quote.** If the quote isn't on the page it names, the fact counts as unclear.
- **FHIR in, nothing out.** It reads `Patient`, `Coverage` and `Organization` and writes nothing to the EHR. The same code runs
  against [Medplum](https://www.medplum.com) and Google Cloud's Healthcare API.
- **One agent on purpose.** It started as the simplest thing that could work. Each iteration moves one decision from the model
  into code, and the same test referrals show whether that helped.

The hosted app runs each referral as a [Temporal](https://temporal.io) workflow, so a restart doesn't lose it, and records every
model call, tool call and FHIR request in [Logfire](https://pydantic.dev/logfire).

One referral, step by step: [docs/how-it-works.md](docs/how-it-works.md).

## Results

The mistake that matters most is a wrong `READY`: a referral waved through that should have been held. So that is measured
first. 38 synthetic referrals, three runs each, before and after the criteria check moved into code:

| | Before | After |
|---|---|---|
| **Wrong `READY`**, of runs that should be held | 27 of 84 (32%) | **12 of 84 (14%)** |
| Good referrals held back | 8 of 30 | 9 of 30 |
| Right answer | 73 of 114 (64%) | 89 of 114 (78%) |
| Median time, without OCR | 12.5 s | 14.0 s |
| Model cost per referral, list price | $0.005 | $0.006 |

**14% is still too high to run without a person.** All 12 remaining wrong `READY`s come from four referrals that the new check
doesn't cover, such as a Medicare Advantage card treated as an ordinary Aetna plan.

These are small, made-up numbers: we wrote the faxes, and had them in view while building the check. They show that the change
did what was intended, not how it would do on a clinic's own faxes. [All results](docs/results.md) ·
[Why each failing case fails](docs/failing-evals.md), with the fax page and the source.

## What it does not do yet

- **Send anything to an insurer, or promise approval.** "Criteria met" means that the fax meets the policy text as we read it.
  The company that reviews scans for the insurer may use other criteria.
- **Check criteria beyond two exams of one insurer.** Other insurers and exams get a small rules table, and
  [some of its answers are wrong](docs/failing-evals.md).
- **Cope with every name.** "O'Connell" written as "OConnell", hyphenated names and "Jr." break the patient search.
- **Handle real patient data.** That needs signed agreements with every vendor, an access log and traces without patient
  details. A clinic's own faxes are also the only real test.

Next: fix the wrong rules and the name search, then chase missing documents with the doctor's office
([roadmap](docs/roadmap.md)).

## Run it

You need [uv](https://docs.astral.sh/uv/) and Python 3.13. From the repo's root, the tests need no key, EHR or model:

```bash
uv sync
uv run pytest agents/intake
```

Tests that need Tesseract or a local Postgres are skipped without them. To run the agent itself, start the
[local EHR with synthetic patients](../../providers/medplum/README.md), install Tesseract and log in to Codex. Then:

```bash
uv run python -m agents.intake run agents/intake/events/fax-2026-12-21-2119.pdf
```

Your EHR gets its own patient ids, and the sample faxes name patients from ours, so read
[docs/running.md](docs/running.md) first. It also covers the viewer and every setting.

| Where | What |
|---|---|
| [events/](events) | The 42 synthetic referrals, as scanned PDFs |
| [agent.py](agent.py), [criteria.py](criteria.py), [ready.py](ready.py) | The agent, Aetna's criteria as data, and the READY check |
| [tests/expected.json](tests/expected.json) | The right answer for every referral |
| [hosted/](hosted/README.md) | The staff app's server: sign-in, work queue, Temporal, limits |

## Do you work with referrals?

If you do intake, prior authorization or clinical informatics, I'd like to hear where this is wrong. Most useful: what makes a
fax a bad one at your clinic, which insurer rules cause the most refusals, and what you would need to see before trusting a
`READY`. [Open an issue](https://github.com/YichiZ/agent-pydantic/issues), without any patient details.
