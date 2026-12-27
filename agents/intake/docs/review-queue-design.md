# Review queue: design

**Changed since by [staff-app-design.md](staff-app-design.md):** there are two roles, a manager can release and
reopen for others, and the queue is at `/queue/`.

2026-12-25. **Approved by the user.** Decided by the user: a queue where employees take NEEDS REVIEW referrals and approve them, with
sign in, sign out and password reset; accounts in the tutor's Supabase project. Everything marked *my call* can still change.

## Why

The agent holds a referral when something is unclear. Today nobody can settle it, so it stops there. The queue lets a person
take it, decide and say why. Those decisions are also the first expert-checked answers we can compare the agent with.

**In:** accounts, queue, take and release, decide with a note, history.
**Out, for now:** contacting a doctor or insurer, writing to the patient record, routing by specialty, alerts, reviewing READY
referrals, real patient data. **It would be a failure if** a stranger could decide something, two people worked on one task
without knowing, or a decision were attached to a summary the person hadn't seen.

## What an employee sees

Two pages (user): the list of tasks, and one task with its details. Each task has its own address.

```
 Review queue    To do 25 | Mine 2 | Waiting 3 | Done 0   Ana   Sign out
 -----------------------------------------------------------------------
 Maybe urgent   Chest CT     Order is marked STAT               [Take]
                Lumbar MRI   Only 2 weeks of therapy            [Take]
                Knee MRI     Birth date doesn't match    Ben, 12 min
```

Opening a task shows the fax and the summary as the viewer does now, then a note box, the question "Was the
agent right?" and three buttons:

| Button | Meaning |
|---|---|
| Approve | The problem is settled; the referral can go ahead |
| Ask the doctor's office | Something is missing or wrong. Needs a follow-up date |
| Reject | This referral won't go ahead |

In this version a button only **records** the decision, and the page says so.

Rules (*my calls*):
- The note is required: how was it settled, or what is missing?
- Order: maybe urgent first, then oldest. "Maybe urgent" means that the fax contains STAT, urgent or emergency. It only
  changes the order, because the word search can be wrong.
- One person holds a task. They can release it. After 30 minutes without activity anyone can take it.
- The agent's answer is never changed. The decision belongs to that exact run; if the referral is run again, it returns to To do.
- The person who decided can reopen it. The first decision stays in the history. If they have left, the owner does it by hand.

### Waiting (user, 2026-12-25)

A referral marked "Ask the doctor's office" isn't finished, so it goes to **Waiting**, not Done. *My calls:*
- The follow-up date is required, from tomorrow to 90 days ahead, by the clinic's calendar (New York). The page suggests three
  days ahead, or the Monday after if that is a weekend.
- On that date it returns to To do, marked "Follow-up due", after the maybe urgent ones and before the rest.
- Anyone can take it earlier, because the office may answer sooner and the person who asked may be away. Their question stays in the
  history. A Take from an out-of-date list is refused, so nobody ends a question they haven't seen.
- If it is then released or left for 30 minutes, it goes to To do, not back to Waiting: too early is safer than forgotten.

### Was the agent right? (user, 2026-12-25)

Every decision needs an answer: **Yes**, **No** or **Can't tell yet**. "Yes" means that it was right to stop here and its facts are
correct. "No" asks what was wrong, one or more of: patient, exam, insurance rule, missing document, urgency, it didn't need a
person, something else. *My calls:* the last two, and "Can't tell yet", because a forced guess would spoil the numbers.

It is asked with the decision and can't be added later, so early decisions count too. The answers are for counting where the agent
fails and for finding new eval cases. They don't change the agent.

## Accounts

- **Sign in** with email and password, **sign out**, and **forgot password**: an email with a link to choose a new one. The forms
  are copied from the tutor app.
- **No sign-up.** The owner adds an employee with one command. They set their first password through "Forgot password".
- **Accounts live in the tutor's Supabase project** (user), where anyone can sign up. So having an account gives no access here.
- **The tutor's daily clean-up must not delete an employee.** It can delete accounts idle for 45 days, but skips those marked
  `never_delete`. The command that adds an employee sets that mark, and stops if it can't.
- **A staff list decides who gets in.** The server checks the account *and* the staff list on every request, so one employee can be
  switched off at once. Everyone else sees "This account has no access to the review queue."
- **The server asks Supabase about the token on every request** instead of only checking its signature. Supabase says that a token stays
  valid until it expires, even after sign-out. A test must show that ours is refused right after sign-out; if it isn't, the server
  looks up the session itself.
- Signing out closes that browser only. Setting a new password signs out the others.
- Every employee has the same rights for now.

## Approaches

| | Trade-off |
|---|---|
| A. Local viewer, pick your name | Quickest, but no real accounts |
| **B. Online with accounts (picked)** | Real use from anywhere; more security work |
| C. Open on the public page | Strangers would approve referrals |

For the accounts:

| | Trade-off |
|---|---|
| **The tutor's project (picked)** | Nothing to set up. Needs the staff list and the `never_delete` mark; emails and password rules are shared with the tutor |
| A new Supabase project | Fully separate, but one more thing to run. **Required before any real patient data** |

The queue's two tables stay in today's database, beside the referrals. Real patient data needs all of it moved out.

## How it is built

- **Page:** `queue.html`, a second page in `web/intake/`, on the same Amplify site. It reuses the fax and summary views. The public page doesn't
  change and doesn't load the sign-in code.
- **Server:** the existing Cloud Run service. New routes, all of which need a staff account:

  | Route | Does |
  |---|---|
  | `GET /api/queue` | The four lists |
  | `GET /api/queue/{job}` | One task with its history |
  | `POST /api/queue/{job}/take`, `/release`, `/reopen` | Changes who holds it |
  | `POST /api/queue/{job}/decide` | Saves the decision, note, follow-up date and the answer about the agent, only for the person who holds it |

- **Database:** two tables in `intake_public`. The browser never talks to them directly.

  ```
  staff    user_id PK (the Supabase account), name, active, added_at
  reviews  id PK, job_id, run_started_at, user_id, taken_at, active_at,
           decision, note, follow_up_on, agent, agent_wrong, decided_at,
           closed_at, closed_why
           -- one open review per job and run, enforced by a unique index
  ```
- **Two people press Take together:** the index lets one win. The other sees "Ben has just taken this".
- **Which referrals:** the published samples that are NEEDS REVIEW, 27 today. Visitors' own runs never enter the queue.
- **Temporal isn't used yet.** Nothing happens after a decision, so there is nothing to wait for. It comes with the
  missing-document chaser.
- **Pausing** the site stops paid runs and chat, not the queue, which costs nothing per use.

## Tests

- No token, a made-up token, a signed-out one, one from a tutor user who isn't staff, and a deactivated employee are all refused on every route.
- Ten people take one task at once: exactly one gets it. A task left for 30 minutes can be taken; its first holder can no longer decide.
- A decision without a note, by someone else, or on an older run is refused.
- Asking the office without a date, or "No" without saying what was wrong, is refused. A waiting referral returns on its date.
- In a browser, against a local Supabase sign-in server: sign in, take, decide, sign out, reset the password, sign in with the
  new one. The signed-out token is refused there too; the automatic tests only imitate Supabase's answer.
- An account that a stranger made with an employee's address: `staff add` ends its sessions and its password.
- Works by keyboard and on a phone.

## Needed from the user

1. In Supabase, add the queue page's address to the allowed redirect addresses.
2. Reset emails go through the tutor project's own mail service, `support@lifeopsapp.com` on Resend (user), so Supabase's limit of
   2 an hour doesn't apply. Before going live, send one real reset email to check it.
3. The names and email addresses of the first employees, added with the command.
4. An OK before it goes live.

## Known limits

- Reset emails share their text with the tutor's, and an employee's account also works in the tutor.
- Only made-up referrals. Real ones also need a separate Supabase project, two-step sign-in, access records and privacy contracts.
- Decisions by people who don't do this job are test data, not expert answers.
