# Intake agent: past results

Older live runs, newest first. The current numbers are in the [README](../README.md#live-results).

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
