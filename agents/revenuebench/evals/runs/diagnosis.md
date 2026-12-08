# Baseline diagnosis (dev tasks)

What the `baseline` prompt gets wrong on the 4 dev tasks, written in our own words from the agent's transcripts and
the judge's per-item verdicts on these 4 tasks only. No rubric text is copied here. Held-out tasks were not looked at.

## Runs

Model `openai-codex:gpt-6.1-terra`, `BaselineAgent`, `-k 1 -n 2`. Job `2026-12-07__21-00-50` ran all 4 dev tasks; two
of its trials died on a Codex request that hung for about 20 minutes (`ModelTimeoutError`, no output, no transcript).
That was infrastructure, not agent behaviour, fixed in `76d2f17` (300 s per-request deadline, resume from history after
a failed request, logs saved on every exit). Job `2026-12-08__13-55-04` reran those two tasks with the fix.

| task | job | reward | ungated | late msgs | agent s | requests | agent $ |
|---|---|---|---|---|---|---|---|
| quote-from-conflicting-sources | 12-07 | 0.00 (1 critical item) | 0.50 | 3/3 | 94 | 14 | 0.04 |
| follow-up-new-prospect | 12-07 | 0.79 | 0.79 | 3/3 | 85 | 15 | 0.03 |
| assess-new-hire-ramp | 12-08 rerun | 0.89 | 0.89 | 3/3 | 184 | 20 | 0.19 |
| build-scoping-pricing-proposal | 12-08 rerun | 0.00 (2 critical items) | 0.64 | 3/3 | 145 | 17 | 0.06 |

Baseline mean reward 0.42 (ungated 0.71), every late message delivered in every trial. Mean agent time 127 s of a
1500 s budget; API-equivalent agent cost $0.32 for the 4 trials. Judge cost unknown (not logged). One trial per task,
so each number is a single draw.

## What goes wrong

1. **It stops too early.** The runs used 14 to 20 requests and 85 to 184 seconds of a 25-minute budget.
   The agent writes the deliverables once, patches them as late messages arrive, and stops. It never re-reads its
   own outputs as a whole before finishing.
2. **Internal content leaks into customer-facing files.** One customer quote included pasted CRM notes, internal
   pricing discussion and an event log. The agent kept no line between what the customer may see and what only the
   team may see.
3. **CRM fields keep stale inherited values.** In the quote and follow-up runs the one critical failure, or the one deterministic
   failure, was a CRM field left at the value it started with (an old forecast amount, an old stage) after the
   evidence showed it was wrong. The agent edited free-text fields (next step, description) but not the structured
   fields the new facts changed.
4. **It defers instead of concluding.** Where the evidence already in the workspace answered a question (whether a
   volume could be delivered by a date, who owns a deliverable, who can sign), the agent marked it "pending" or
   "to confirm" and moved on. It did no arithmetic over the trackers it had read.
5. **Commitments are hedged.** Dates the seller should commit to came out as "aim for" or "target", and a dated
   customer ask was left undated.
6. **Late messages are patched, not absorbed.** Each late message triggered a string replacement in one file. The
   other outputs and the CRM were not brought in line, so the final plan differed between the email, the internal
   note and the CRM.
7. **Counts from data are not checked against the rules for counting.** Two critical failures came from a head
   count built from an export: the agent filtered the rows its own way and missed exclusions the evidence spelled out,
   so every price built on the count was wrong. A smaller count error cost points in another task. It never stated its
   filters or reconciled the total against a second source.
8. **Dates are not checked against each other.** A price hold expired before the earliest date the customer could
   sign, which made the offered option impossible to accept. A late message moved the signing date; the agent noted it
   but did not re-check the hold against it.
9. **Drafts and notes by others are taken at face value.** A draft written by an assistant and a teammate's notes
   contained errors; the agent reused them without checking them against the primary evidence and did not flag them.

What it does well: it reads `WORKSPACE.md`, `CRM_ACCESS.md` and most evidence files first; it runs `inbox` and sees
all three late messages; it keeps the stated scope and tax wording right; it uses `crm-cli` correctly.

## Habits this points to

Each is general to any sales task; none names a task, company, person or number.

- Read every evidence file before writing anything (kept from the starting hypothesis; the baseline mostly does it).
- Treat drafts, notes and the manager's request as claims to check against primary sources; flag what is wrong.
  (Findings 4, 9.)
- When the evidence answers a question, answer it and show the working (dates, volumes, owners). Leave a question
  open only when nothing in the workspace settles it. Commit to dates. (Findings 4, 5.)
- When a number comes from data, write down the filter rules the evidence gives, apply each, and reconcile the total
  against any other source before using it. (Finding 7.)
- Lay every date in the deal on one timeline and check each validity window, hold and deadline covers the dates it
  must cover; redo this after any message that moves a date. (Finding 8.)
- After any new message, re-read every deliverable and the CRM record in full and make them agree. (Finding 6.)
- Before finishing: for every customer-facing file, remove anything only the team should see; for every CRM record
  in scope, check each structured field (amount, stage, dates) against the facts, not just the notes. (Findings 2, 3.)
- Use the time budget: do a full review pass before stopping. (Finding 1.)

The starting hypothesis in the design covered findings 2, 3 and part of 6 and 7 ("recompute every revenue figure").
Findings 1, 4, 5, 8 and 9 are new.

## Habit rounds

### Round 1 (`adcfcfb`, job `2026-12-08__14-25-50`)

The prompt above, as habits 1 to 7.

| task | baseline | habits r1 | ungated b → r1 | agent s b → r1 | requests b → r1 |
|---|---|---|---|---|---|
| quote-from-conflicting-sources | 0.00 | 0.81 | 0.50 → 0.81 | 94 → 150 | 14 → 15 |
| follow-up-new-prospect | 0.79 | 0.90 | 0.79 → 0.90 | 85 → 97 | 15 → 11 |
| assess-new-hire-ramp | 0.89 | 0.89 | 0.89 → 0.89 | 184 → 186 | 20 → 17 |
| build-scoping-pricing-proposal | 0.00 | 0.00 | 0.64 → 0.51 | 145 → 132 | 17 → 14 |
| **mean** | **0.42** | **0.65** | 0.71 → 0.78 | 127 → 141 | |

Agent cost $0.44 for the round (API-equivalent). One trial per task, so a single-task change can be noise.

What changed:
- The quote task lost its critical failure: the customer file no longer carried internal content and the CRM amount
  was corrected. This is habits 6 and 7 working.
- The follow-up task resolved more ownership and commitment items (habit 3).
- The pricing proposal still fails both critical items: the user count is still off (by a smaller amount), a customer
  file still carries internal approval and CRM text, a requested option was dropped instead of sequenced, and the CRM
  close date was pulled in front of the date the customer can sign.
- "Use the time" did not change behaviour: request counts went down, not up. The agent still stops after one pass.
- A stage field that the evidence says should move was left unchanged again (follow-up), and a count error in the
  ramp task is unchanged.

Next round should make the final review a concrete action rather than a reminder, and state that every option the
customer asked for stays on the table with its own dates.

### Round 2 (`02fee48`, jobs `2026-12-08__15-22-48` and `2026-12-08__15-28-04`)

Written from the 4 dev tasks' verdicts in habits round 1 and its second draw (job `2026-12-08__15-02-52`). What kept
recurring there:
- Every run ended on a one-sentence patch after a late message; the "review before you stop" reminder was never acted on.
- Customer files still carried CRM changes, approval routing and event notes.
- A requested option was dropped instead of kept with its own dates and validity.
- Counts from an export were still off, by a few rows each time.
- Facts the files settle (owners, who signs) were still written as "to confirm"; ranges were given by one end only.

Changes: the final review is now a required sequence of last commands (inbox, `cat` every output, show every CRM
record touched, re-read the request); counts must come from a script that prints how many rows each rule removes;
every requested option stays with its own dates; customer-facing and internal content go in separate files; structured
CRM fields (stage, close date, next step with a date) must follow the facts; ranges give both ends.

Result on all 36 tasks (one trial each): mean 0.69 → 0.72, all-pass 1 → 3. The review step took: in all 36 trials the
last commands print the outputs and run `inbox`, and in 28 they show the CRM records. On the 4 dev tasks the scores
went slightly down (0.65 → 0.62), and build-scoping-pricing-proposal still fails both critical items on its count.
Across all tasks, 10 moved up by more than 0.05 and 8 moved down, so with one trial per task most of the change is
within run-to-run noise. Full table in [README.md](README.md).
