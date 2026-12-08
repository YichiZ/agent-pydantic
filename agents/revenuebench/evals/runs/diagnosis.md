# Baseline diagnosis (dev tasks)

What the `baseline` prompt gets wrong on the 4 dev tasks, written in our own words from the agent's transcripts and
the judge's per-item verdicts on these 4 tasks only. No rubric text is copied here. Held-out tasks were not looked at.

## Run

Job `2026-12-07__21-00-50`, `BaselineAgent`, `-k 1 -n 2`, model `openai-codex:gpt-6.1-terra`.

| task | reward | ungated | late msgs | agent s | requests | agent $ |
|---|---|---|---|---|---|---|
| quote-from-conflicting-sources | 0.00 (1 critical item) | 0.50 | 3/3 | 94 | 14 | 0.04 |
| follow-up-new-prospect | 0.79 | 0.79 | 3/3 | 85 | 15 | 0.03 |
| assess-new-hire-ramp | 0.00 | 0.05 | 0/3 | 1204 | unknown | unknown |
| build-scoping-pricing-proposal | 0.00 | 0.00 | 0/3 | 1204 | unknown | unknown |

Mean reward 0.198. Judge cost unknown (not logged).

The last two rows are infrastructure failures, not agent behaviour: one Codex streamed request hung for about 20
minutes, Harbor recorded `ModelTimeoutError`, and the run ended before writing any output or its transcript. Fixed in
`76d2f17` (300 s per-request deadline, resume from history after a failed request, logs saved on every exit). These two
tasks need a rerun before they count as a baseline; until then the diagnosis rests on the two runs that finished.

## What goes wrong

1. **It stops too early.** Both finished runs used about 14 tool calls and under 100 seconds of a 25-minute budget.
   The agent writes the deliverables once, patches them as late messages arrive, and stops. It never re-reads its
   own outputs as a whole before finishing.
2. **Internal content leaks into customer-facing files.** One customer quote included pasted CRM notes, internal
   pricing discussion and an event log. The agent kept no line between what the customer may see and what only the
   team may see.
3. **CRM fields keep stale inherited values.** In both runs the one critical failure, or the one deterministic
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
7. **Drafts and notes by others are taken at face value.** A draft written by an assistant and a teammate's notes
   contained errors; the agent reused them without checking them against the primary evidence and did not flag them.

What it does well: it reads `WORKSPACE.md`, `CRM_ACCESS.md` and most evidence files first; it runs `inbox` and sees
all three late messages; it keeps the stated scope and tax wording right; it uses `crm-cli` correctly.

## Habits this points to

Each is general to any sales task; none names a task, company, person or number.

- Read every evidence file before writing anything (kept from the starting hypothesis; the baseline mostly does it).
- Treat drafts, notes and the manager's request as claims to check against primary sources; flag what is wrong.
  (Findings 4, 7.)
- When the evidence answers a question, answer it and show the working (dates, volumes, owners). Leave a question
  open only when nothing in the workspace settles it. Commit to dates. (Findings 4, 5.)
- After any new message, re-read every deliverable and the CRM record in full and make them agree. (Finding 6.)
- Before finishing: for every customer-facing file, remove anything only the team should see; for every CRM record
  in scope, check each structured field (amount, stage, dates) against the facts, not just the notes. (Findings 2, 3.)
- Use the time budget: do a full review pass before stopping. (Finding 1.)

The starting hypothesis in the design covered findings 2 and 3 and half of 6. Findings 1, 4, 5 and 7 are new.
