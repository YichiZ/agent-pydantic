# Roadmap

Ideas from 2026-12-25. The work queue and a first dashboard are built, see
[staff-app-design.md](staff-app-design.md); nothing else here is. The order is a proposal.
[design.md](design.md#later-iterations-one-change-at-a-time) has the engineering steps; "design N" below means its later
iteration N. Each idea needs its own short design first.

**The goal:** today the agent *labels* a referral. The roadmap makes the system *move it forward*, with a person deciding
wherever a mistake could harm someone.

| Phase | What | Why now |
|---|---|---|
| 0. Fix the base | Grader, expected answers, approval rules, patient search | Everything later is measured by the evals and works from the rules |
| 1. Move referrals forward | Approval number check, missing-document chaser, work queue | Most useful to a clinic |
| 2. Handle real faxes | Splitter, duplicates, bad scans | Needed before a clinic's real faxes |
| 3. Earn trust | Change replay, accuracy by type | Needed before anything runs without a person |
| 4. Show the value | Approval packet, dashboard, denial tracker | Needs real use |

## 0. Fix the base

- **Grader and expected answers.** Judge what a summary means, not which words it contains. Never count READY on the wrong
  patient as an expected failure.
- **Rules library** (design 8). Every approval rule has a source link, a date and an age limit; one insurer can have a
  separate list for children. Say "not checked" for the rest. Later: an alert when an insurer changes its list.
- **Patient search** (design 7). Names with initials, titles, hyphens and suffixes.

*Done when:* every approval answer in the evals links to the published rule behind it, and the grader rejects
hand-written wrong summaries.

## 1. Move referrals forward

### Approval number check
Find the insurer's approval number on the fax; check that it covers this exam and hasn't expired. If there is none, ask the
ordering doctor's office, which normally requests it. No sample has a number yet, so the evals come first.

### Missing-document chaser (my pick)
1. The agent finds that a document is missing.
2. It drafts a request to the doctor's office. A person approves it before it is sent.
3. The referral waits, for days if needed, with reminders. Temporal already survives restarts while waiting.
4. A reply arrives, is matched to the referral, and the agent reads it again.
5. No reply by the deadline: a person is told to phone.

*Hard part:* matching a reply to the right referral. *Start with:* made-up replies, nothing really sent.

### Work queue (first, user, 2026-12-25)
Design: [review-queue-design.md](review-queue-design.md).

**Built:** one shared queue of the NEEDS REVIEW referrals in the [staff app](staff-app-design.md), possibly urgent ones first. Staff
sign in, take a referral, decide with a note, and say whether the agent was right. A question to the doctor's office comes back on
its follow-up date. Every decision is kept.

**Still to do:** the rest of this section. Sort referrals by reason, alert someone about urgent ones, add deadlines with a backup
person, review READY referrals too, and turn corrections into eval cases.

Code will send each held referral to a queue by its reason:

| Reason | Goes to |
|---|---|
| Unclear patient, inactive coverage | Front desk |
| Approval rules, treatment too short | Insurance specialist |
| STAT, red-flag symptoms, implants, wrong exam | Nurse or radiologist, alerted at once |
| Missing documents | The chaser above |

Corrections become candidate eval cases.

- **Wrong READYs never reach a queue of held referrals.** Review every READY at first, then a sample.
- **Rubber-stamping.** Ask reviewers to confirm the fact in doubt, and mix in known-wrong cases.
- **Nobody answers.** Every queue has a deadline and a backup person.
- **Reviewers disagree.** Give some cases to two people and measure it.

*Next:* a reason label and a deadline. Add routing once there are several reviewers. *Needs:* one or two people who do this job.

## 2. Handle real faxes

- **Splitter.** One fax with several patients, or one patient's pages in two faxes.
- **Duplicates.** Link a resent fax to the first one, so nobody books twice (design 9 covers the exact same file).
- **Handwriting and bad scans.** Use a vision model when OCR is unsure, and show staff what couldn't be read.

## 3. Earn trust

- **Change replay.** Before a prompt, model or rule change, rerun past referrals and show which decisions change.
- **Accuracy by type.** Track it per insurer, exam and reason. The agent acts alone only where it has earned it.

## 4. Show the value

- **Approval packet.** One PDF with the notes, dates and quotes that the insurer asks for.
- **Operations dashboard.** Time saved, what is stuck and why, which offices send incomplete faxes.
- **Denial tracker.** Record the insurer's final decision. It shows whether READY was really ready.

## What to measure

- Wrong READY: how many of those marked READY were wrong, counted by referral.
- Time from fax to next action, and staff minutes per referral.
- How often a reviewer overrules the agent.
- Share of referrals cleared without a person, by type.

## Before any real fax

A privacy contract with the clinic and every vendor that receives patient data, logins and access records, a separate database, and a
health lawyer's review. See [design.md](design.md#next-steps-beyond-that).

## Open questions

1. Who are the first one or two reviewers?
2. Does the clinic request approvals itself, or only confirm them?
3. Does READY mean "our checklist is complete" or "the insurer will probably approve"?
