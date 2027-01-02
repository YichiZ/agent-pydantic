# Checking the insurer's criteria

Status: approved 2026-12-22; built, not merged. Plan: [criteria-plan.md](criteria-plan.md). Extends
[design.md](design.md); a first, small piece of its "code decides" step.

## The problem

Our rule for a spine or knee MRI asks for a document: "conservative therapy notes". Insurers approve facts, not
documents: how long the treatment lasted, for which problem, and whether it helped. So the agent said READY for a
patient with 2 weeks of therapy when Aetna asks for 6. The coordinator would send it and it would likely be denied.

Three evals failed this way, 0 of 3 runs each: [2119](failing-evals.md#fax-2119), [2027](failing-evals.md#fax-2027) and
[2106](failing-evals.md#fax-2106).

## Goal

The agent never says READY for an Aetna lumbar or knee MRI unless code has found that the fax meets a published
criterion, with a quote for each fact.

**Not in this change:** other insurers and exams, plan types (Medicare Advantage, Medicaid), the wrong CT rules,
patient matching, a criteria editor, a rule engine, reading policies with a model.

**It would be a failure if** the agent became so cautious that good referrals stop getting READY. The evals below
measure both directions.

## Approaches

| | How | Trade-off |
|---|---|---|
| A. Better rule text | Add "at least 6 weeks" to the rule; the model judges | Smallest change, but the model does the date arithmetic and the deciding, and can vary |
| **B. Criteria table (picked)** | The model extracts facts with quotes; code compares them with the criteria | Same facts, same answer, traceable to a page and a policy. Someone must enter and update each policy |
| C. The model reads the policy | Give it Aetna's page with the fax | Covers many policies fast, but a misread policy is hard to notice |

## How it works

```
payer_rule(Aetna, 72148)   → prior auth needed, notes needed, criteria: yes      (code, as today plus one field)
model reads the pages      → facts, each with page and quote                     (model)
check_criteria(facts)      → met | not met | unknown, with reasons               (code, new tool)
model writes the summary   → includes the verdict and reasons                    (model, as today)
before it is accepted      → READY without "met" is refused                      (code, new)
```

The last step matters most. Without it, the model could ignore the verdict.

### The facts the model extracts

| Fact | Values |
|---|---|
| Injury caused it | yes, no, unclear |
| Nerve finding on exam: reflex or strength changed in the leg | yes, no, unclear |
| Degenerative spine disease or spondylolisthesis | yes, no, unclear |
| Each course of treatment | kind (therapy, chiropractic, medication, home exercise, other), start and end or the length as written ("6 weeks of ibuprofen"), same body part and side as the exam (yes, no, unclear), result as the clinician states it (not improved, improved, not assessed, unclear) |
| Warning signs | any of: possible cord or cauda equina compression, infection, tumor, fracture, fast-worsening or major weakness |

- Every value except "unclear" needs a page and a quote. Code checks the quote with the viewer's `citations.find`. If the
  quote is not on that page, the fact counts as unclear.
- "No" needs a quote too: "No trauma recalled" supports "no injury"; silence does not.
- Each date or length must appear in its own quote, and no course may end after the referral arrived. The sentence with
  the start date must be about treatment: "back pain since 09/01/2026" and "PT ordered 09/01/2026" are not a start. A
  length must be whole, not the 6 of "4-6 weeks". One bad date or length makes the length of that course unknown.
- **If the start date begins a range, the course ends when that range ends.** A range is a dash, "to", "up to"
  or "through", then a date. "PT 09/08/2026 - 09/20/2026" is 13 days. If the model gives a visit on 11/17/2026 as the
  end, code refuses the start and asks for the range's own end.
- "Continue for 4 more weeks" is a plan, not treatment.
- A course still running ends on the date of the note that describes it.
- Warning signs are the exception: if the fax mentions none, the list is empty. Otherwise every fax would be unknown.

### The criteria, as data

In a new `criteria.py`, next to the rules. Each policy has a link, a review date and a list of ways to qualify.
**Meeting one way is enough; every condition in that way must hold.**

| Policy | Way to qualify | Conditions |
|---|---|---|
| [Aetna 0236](https://www.aetna.com/cpb/medical/data/200_299/0236.html), spine, reviewed 2026-04-09 | Pain with radiculopathy | nerve finding, and 6 weeks of treatment without improvement |
| | Degenerative disease or spondylolisthesis | that diagnosis, and 4 weeks of treatment without response |
| [Aetna 0171](https://www.aetna.com/cpb/medical/data/100_199/0171.html), extremities, reviewed 2026-03-31 | Knee pain, swelling or giving way, no injury | no injury, and 3 weeks of treatment without response |

Both policies count medication and rest as conservative treatment. Neither requires physical therapy.

**Left to a person on purpose:** both policies have other ways to qualify, and some need judgement. An injured knee needs
X-rays and a picture that "remains uncertain"; true locking must be told apart from a brief catch; warning signs
skip the waiting period but are often urgent. Code never says "met" on these grounds; a person decides.

### How code decides

- **Length:** days from start to end, both included. 6 weeks is 42 days. If a fax gives both dates and a length, the
  shorter counts. Met needs both a start and an end date. Without both, a written length can only show that a course
  was too short; if it reaches the limit, the condition is unknown and we ask for the missing date, because "6 weeks" may
  be a plan. Courses are not added together: one course that meets every condition is enough, and the others do not
  count against it.
- **No improvement:** only if the clinician says so. "Improved" is not met. "Not assessed" and unclear are unknown. Code
  does not judge pain scores.
- **A condition** is met, not met or unknown. A way is met if all its conditions are, not met if any is not, else
  unknown.
- **The verdict** is met if any way is met. Otherwise it is unknown if any way is unknown, or if the knee was or may
  have been injured. Otherwise it is not met, and the reason says "by the ways we check", since the policy has others.
- **A warning sign always wins:** the verdict is unknown even if a way is met, so a person sees it.

### What the coordinator sees

| Verdict | Outcome |
|---|---|
| met | READY, if everything else is in order |
| not met | NEEDS REVIEW, with the gap: "2 weeks of therapy (p3); Aetna 0236 asks for 6" |
| unknown, and no treatment is recorded | MISSING DOCUMENTS, with a request for the therapy notes |
| unknown otherwise | NEEDS REVIEW, with the question to ask: "Was the knee injured? p2 says only 'after basketball'. Therapy lasted 2 weeks" |

**When the fax doesn't say enough, stop and ask** (decided with the user, 2026-12-22). Each condition in `criteria.py`
has its question, so code returns the exact words and the model copies them into **Next action**. For 0812: "Ask
Dr. Reilly: did the exam show any reflex or strength change in the leg, or is there a degenerative spine diagnosis?"
Only what is missing is asked, and nothing is asked if no answer could help: 2119 has 2 weeks of treatment, too short
for either way.

**Next action** also carries the reason, with the length found and the limit: "5 weeks of treatment; Aetna 0236 asks for
6". A coordinator reads that line first, and a question alone would hide that the treatment was too short.
**Prior authorization** gives the policy's link and the date we reviewed it.

Not chosen: READY with a warning, which brings back the wrong READY; and a fourth label, NEEDS INFORMATION, which
changes the agent, viewer and evals. The label is worth adding if many referrals stop only for missing details.

The verdict can only stop a READY; it never creates one. Missing documents work as today, with two clarifications:

- A warning sign comes first: NEEDS REVIEW, even with no treatment note.
- For these two exams, any note that records a course of treatment with its dates or length counts as the "conservative
  therapy notes", because the policies count medication too. No such note is MISSING DOCUMENTS only when a
  note could change the verdict. If the other facts already rule out every way, it is NEEDS REVIEW.

### Refusing a wrong READY

Before a summary is accepted, code checks it against this run's tool calls:

1. The title must end in one of the three outcomes. "READY to schedule" or a bold READY is sent back, not ignored.
2. For READY, the summary must name exactly one looked-up patient, by id (`Patient/123`).
3. For READY, `payer_rule` found a rule for an insurer that patient has active coverage with, according to the EHR.
4. For READY, every insurer with active coverage for the patient, and with criteria for the exam, needs "met" from
   `check_criteria`.

If a check fails, the model gets the reason and writes the summary again, at most twice. If it still fails, the run ends
with an error and nothing is shown as READY. This uses Pydantic AI's output validator; nothing new to install.

**The first verdict stands.** Otherwise the model could turn "unclear" into "no" until the check passes. If a quote does
not support its fact, the model may correct it once before the verdict is given; after that, calling again returns the
same verdict.

### Worked examples

| Fax | Facts | Verdict |
|---|---|---|
| 2119, back | reflex reduced (p2); 12/03 to 12/16 is 14 days (p3) | not met: 14 days, not 42 |
| 2027, knee | injury unclear (p2); 14 days (p3) | unknown: 14 days, not 21, and we must ask whether the knee was injured |
| 2106, knee | injury unclear; result "not assessed", 1 of 12 visits (p3) | unknown: nothing shows the treatment was done and failed |
| 1528, back | ankle reflex 1+ (p3); 09/08 to 11/17 is 71 days, "failed" (p6) | met: READY |

## Two expected answers change

Reading the real policies shows that two cases we called READY do not clearly qualify:

- **0812, our main example:** 8 weeks of therapy, but no exam finding and no degenerative diagnosis. It becomes NEEDS
  REVIEW, with a question for the doctor. The step-by-step test and the README walkthrough move to 1528, which qualifies.
- **1449:** a knee with "pain and locking". The fax does not say whether it was injured or whether the knee truly locks.
  It becomes NEEDS REVIEW.

These answers change because of the policy text, not to raise the score. The change was committed before the new code ran.

## How we know it works

**Four new faxes**, because only 1528 would be left to prove that a good Aetna referral still gets READY:

| New case | Expected |
|---|---|
| Knee, "no injury", 4 weeks of treatment, no improvement | READY |
| Back, degenerative disease, 5 weeks of treatment, no nerve finding | READY |
| Back, nerve finding, 5 weeks of treatment, degenerative disease not mentioned | NEEDS REVIEW |
| Back, possible cauda equina, no treatment note | NEEDS REVIEW, and the summary names the sign |

**Tests without a model:** the length limits (41 and 42 days, 27 and 28, 20 and 21), every combination rule above, a quote
that is not on its page, a date that is not in its quote, a changed answer after the verdict, and each refusal.

**Live, 3 runs per case, compared with the baseline of 2026-12-22:**

- 2119, 2027 and 2106 pass 3 of 3.
- 1528 and the two new READY cases pass 3 of 3.
- No other case passes less often than in the baseline. If one drops by a single run, repeat it before deciding.
- 0812, 1449 and 2027 ask the right question in 3 of 3 runs.
- We count how many Aetna spine and knee referrals stop **only** because details are missing. If it is most of them,
  coordinators will start to ignore the agent. Our made-up faxes can't give the real rate; a clinic's faxes can. Each
  verdict is in Logfire, so it can be counted from the first day.
- We report time and cost per referral before and after; one more tool call should add a few seconds.

## Known limits

- **eviCore reviews imaging for Aetna** and publishes its own guidelines, for the
  [spine](https://www.evicore.com/sites/default/files/clinical-guidelines/2026-04/EviCore_Spine%20Imaging_V2.0.2026_Eff09.01.2026_Pub04.14.2026.pdf)
  and for [joints and muscles](https://www.evicore.com/sites/default/files/clinical-guidelines/2026-04/EviCore_MSK%20Imaging_V2.0.2026_Eff09.01.2026_pub04.17.2026.pdf).
  They usually ask for 6 weeks of treatment that failed and then a new contact with the doctor's office, and for the knee also
  X-rays. We accept less: 4 weeks for a degenerative spine, 3 for a knee that was not injured, and no check of the contact or
  the X-rays. We found no source that says which text wins for an Aetna member. "Met" means "meets Aetna's published policy",
  not "will be approved", and the summary says so.
- **The model can still misread a fact** and quote a real line for it. Code proves that the quote exists, not that it
  means what the model says. The policy word can even sit in a denial, such as "no fracture or spondylolisthesis".
- **A missed warning sign is not caught by code.** An empty list needs no quote.
- **Old treatment counts.** The policies we read set no age limit, so the summary shows the dates and a person judges.
- **The exam comes from the model.** If it looks up the wrong CPT code, code does not notice.
- **Attendance is not checked by number.** Neither policy sets a number of visits, so we do not invent one; the summary
  quotes the visits. A note saying "1 of 12 visits, no improvement" would pass.
- **An end date from another place is not checked for meaning.** If no range follows the start date, a visit date can
  stand for the end, even if the page says that treatment stopped earlier. Code does not see these as ranges: two dates
  with no dash between them, "PT start: … End: …", and a weekday before the end date.
- **A dash followed by other numbers goes to a person:** "PT 09/08/2026 - 10/12 visits attended" looks like a range.
  "PT 09/08/2026 until 10/20/2026" goes to a person too, because code refuses a start date with "until" near it.
- **A certification period looks like dates of care.** "Certification: PT 09/08/2026 - 12/07/2026" can pass as treatment.
- **"PT for low back pain since 09/08/2026" goes to a person,** because the date may be when the pain began.
- **The one correction may also change other facts.** Code does not compare the two calls.
- **A fax with a length but without both dates goes to a person,** even if it says "completed 6 weeks of therapy".
- **Policies change.** The review date is shown, but nothing warns us when Aetna updates a page.
- **Aetna Medicare Advantage** must not get these criteria. If the words "Medicare" or "Medicaid" appear anywhere in an
  Aetna fax, the verdict is unknown and the referral goes to review. Fixing the rule lookup itself is the next change.
- **A Medicare or Medicaid plan whose name doesn't show it** is not recognised, in the EHR or in a tool call.
- **UnitedHealthcare spine and knee MRIs stay as they are**, checked only for a note. The summary says "criteria not
  checked".

## What changes in the code

| File | Change |
|---|---|
| `criteria.py` (new) | The facts, the two policies and the check |
| `quotes.py` (new) | Whether a quote supports its date or length |
| `ready.py` (new) | The new tool and the READY check |
| `rules.py` | `payer_rule` also returns whether criteria exist |
| `agent.py` | A new step in the instructions; uses the tool and the READY check |
| `citations.py` | Also finds a quote's place in the page's text |
| `models.py` | The outcomes and the title's ending, moved from `agent.py` |
| `__main__.py` | A run that ends in an error removes the event's old summary, which could still say READY |
| `tests/` | Offline tests, two changed answers, four new faxes |

The agent's instructions change, so approving this design approves that too. The viewer needs no change. Moving the
criteria into Supabase waits until someone who does not write code needs to edit them.
