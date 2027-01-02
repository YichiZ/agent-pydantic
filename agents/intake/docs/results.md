# Intake agent: results

The current numbers first, then older live runs, newest first. The short version is in the [README](../README.md#results).

## Current results (2026-12-22)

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

Fourteen of the 42 cases fail for a reason we know. [failing-evals.md](failing-evals.md) explains each one, with the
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
`fax-2132` run that finished was right, but its target of 3 right runs out of 3 is not met. A run on your own
machine (`python -m agents.intake run`) has no time limit yet, so it can wait 15 minutes before it ends in an error. The staff
app waits at most 2 minutes for each answer from the model.

The gap cases were chosen for failing: 17 candidates were tried and the six that failed every time were kept; `fax-2119`, a
spine version of `fax-2027`, was added after. Of the other candidates, a pacemaker, a positive pregnancy test, an
unsigned order, a missing page, a diagnosis that doesn't fit the exam, two orders in one fax, an old therapy note and an
order for another imaging center passed 3 of 3; an exam already done last month passed 2 of 3, and a 13-month-old order
2 of 4. One was a flawed first draft of `fax-1935`. These runs were before the criteria check.

OCR was checked against the text that 18 of the cases were drawn from: 981 of 986 pieces are found, and none of the five lost
ones decides a case. Older runs, the OCR settings comparison and how the prompt was tuned are below.

## Current data (2026-12-20)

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

## OCR only (2026-12-21)

The typed page text was removed from the event JSON and the hidden text layer from the PDFs (the drawn pages are
pixel-identical). One run of the 13 events: normal 10/10, tricky 2/3 (the miss is `1233`, as before); the happy-path
test passed 3 of 3. The viewer found all 134 quotes the
summaries attribute to a page. That checks the quote is there, not that the conclusion drawn from it is right.

## PDFs (2026-12-21)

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

## Seed-42 data (2026-12-20)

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

## Changes while aligning the normal cases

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

## Last run (run 6, e2e)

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

## Where the baseline breaks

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
