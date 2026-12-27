# Tracked runs, chat and public hosting: design

**Changed since by [staff-app-design.md](staff-app-design.md):** nothing is public any more, and the limits are per person, not per network address.

2026-12-23. Steps 3 (Temporal) and 4 (chat) of [design.md](design.md), plus hosting both on a public page. The user
approved the approach, the hosting and the limits in conversation on 2026-12-23. Items marked *my call* were not
discussed.

## Why

Today a referral runs only from a terminal on one Mac. If that process dies, the run is lost. A coordinator can read a
summary but can't ask anything about it.

After this change:

- Each run is a job whose steps can be watched, and which finishes even if the machine running it dies.
- A coordinator can ask "Why is Ethan King's referral held?" and get an answer that points to the page it came from.
- Anyone with the public link can do both, on made-up referrals.

**It would be a failure if** a crash paid for the same agent run twice when its result was already saved, a visitor
could run up a bill, patient details reached Temporal, or the chat stated something it had not looked up.

**Not in this change:** uploading faxes, logins, approving or correcting a referral, fax and email intake, writing to
the EHR, the insurer rules and patient matching fixes. The intake agent's prompt, tools and rules don't change.

## What a visitor sees

```
┌ Synthetic data. No real patients. ───────────────────────────────────────┐
│ Referrals        │ Ethan King, lumbar MRI         │ Ask about referrals   │
│ ● Ethan King     │ NEEDS REVIEW                   │ > Why is this held?   │
│   Maria …        │ [Run it again]                 │ Aetna asks for 6 weeks│
│   …              │ ✓ Read the fax        3 s      │ of treatment; the fax │
│                  │ ✓ Check the referral  14 s     │ shows 2. [page 2]     │
│                  │ … Save the result              │                       │
│                  │ summary | fax page             │ [ ask a question… ]   │
└──────────────────────────────────────────────────────────────────────────┘
```

- The list, summaries and page images load as plain files, as they do now. They still work if the API is down.
- "Run it again" starts a real run of that sample and shows its steps live. The new result gets its own address; it
  never replaces the one in the list.
- A citation in a chat answer opens the page with the quote highlighted.

## Approaches

**Where it runs**

| | Trade-off | |
|---|---|---|
| **Google Cloud Run + Google's FHIR server** | About $0 when idle; runs our Docker image. First request after a quiet time is slow | **Picked** (user) |
| A small AWS server | Always on, $7 to $24 a month | No: cost |
| AWS Lambda | About $0, but the OCR program needs an image, which Temporal's guide does not cover | No |
| Daytona | Its free tier can't reach Temporal; about $49 a month if always on | No |

**How the worker starts**

| | Trade-off | |
|---|---|---|
| Temporal starts it (Serverless Workers) | Least code of ours, but a public preview. It needs access from outside the Google organization, which `iam.allowedPolicyMemberDomains` forbids | No |
| Always on | Simple; far beyond the free allowance | No |
| The API runs it while the visitor's page is open | No extra parts. But Cloud Run stops the processor when no request is open, so closing the page could fail the run | No |
| **Google Cloud Tasks calls the API, once per run** | One more service, free at this size. Its request stays open until the run ends, whatever the visitor does, and it calls again if the server dies | **Picked** (my call, after finding the rule above) |

**How the agent runs inside Temporal**

| | Trade-off | |
|---|---|---|
| Each model and tool call is its own activity (Pydantic AI's Temporal support) | A crash repeats one call, not the whole agent. But tools would get a *copy* of the run's facts, and our READY check depends on what the tools recorded there. It would also put prompts and patient details in Temporal | No |
| **The whole agent is one activity** | A crash in the middle repeats the agent, about $0.006 and 14 s. The READY check works unchanged | **Picked** |

## How a run works

```
page ── POST /api/runs {event_id} ─► check limits, insert job (pending), queue a task named after the job
page ── GET /api/runs/<id> ────────► the job and its steps, asked again every 1.5 s until it ends

Cloud Tasks ── POST /internal/work {job_id} ─► start workflow "referral-<job id>" (or join it), and run a worker for
                                               this job until the workflow ends. The request stays open all that time.
ReferralWorkflow(job_id)
  1. read     draw the pages, OCR them, save the event on the job
  2. agent    run the intake agent, save its result in job_steps
  3. finish   mark the job completed, with its decision and summary
  on error    mark the job failed, with a message that is safe to show
```

| Step | Time limit | Attempts | If it runs twice |
|---|---|---|---|
| read | 3 min, with the same heartbeat as below | 3 | Overwrites the same event |
| agent | 4 min; 2 min for each model request, not repeated by the OpenAI library; 150 s for all of them; heartbeat every 10 s, lost after 30 s | 3 (first 2, raised 2026-12-27) | If its result is saved, returns it without calling the model |
| finish | 15 s | 5 | Same update; only a job that isn't finished can change |

- **Temporal only sees job ids, step names and error types.** Activities take a job id and return nothing else. Errors
  are replaced before they leave an activity, because their messages can hold page text.
- **Each job has its own Temporal task queue,** so its steps go only to the worker whose request is open, never to one
  that Cloud Run has paused.
- **If the server dies,** the open request fails, Cloud Tasks calls again, and the new worker continues after the last
  saved step. The whole workflow has 12 minutes and each call 15, so a call never ends before its workflow.
- **The agent can be paid for three times, never more.** That happens if the process dies after the model answers and before
  the result is saved, or if it loses contact with Temporal but keeps running. Each attempt makes its own reservation,
  so the daily cap still holds.
- **Starting twice is safe.** The workflow id comes from the job id, and Temporal is told to refuse an id it has seen,
  even a finished one. The second call then joins the first.
- **A paid answer survives a short database outage.** Saving it is tried again for up to a minute.
- **A job that hasn't started after 5 minutes** (its task was lost, or the queue is long) is shown as failed. If its
  task arrives later, the job is failed for good and doesn't run. The same goes for one still unfinished after 15
  minutes, when its workflow is over.
- **A new deployment** can meet a workflow started by the old one. Any change to the order of steps uses Temporal's
  patching, and a test replays a saved history.

The terminal command `python -m agents.intake run` keeps working as it does now, without Temporal, so evals stay simple.

## Data

A separate Postgres schema, `intake_public`, in the same Supabase project (*my call*). Visitors can't touch the rows
behind the evals, and the server's login `intake_public_app` has rights on this schema only: it can't read the tutor's
tables or `healthcare_intake`.

```
jobs          as healthcare_intake.jobs, plus visitor (null for the 42 published results) and current_step
              event_id is unique only among the published results
job_steps     job_id, step, output jsonb, attempts, started_at, finished_at, cost_usd   PK (job_id, step)
chats         id, visitor, created_at
chat_messages chat_id, n, messages jsonb, answer jsonb, cost_usd, created_at             PK (chat_id, n)
usage         id, day, visitor, kind (run | chat), reserved_usd, actual_usd, created_at
```

`visitor` is a keyed hash of the network address, never the address itself, and is used only for limits. Row level
security is on, with one policy, for the server's login. Visitors' runs and chats older than 30 days are deleted when a
new run starts.

**Patient records** go to an R4 store in Google's Healthcare API: the patients, their coverage and the insurers, about
400 records, copied from local Medplum with the same ids. Ids matter because summaries and expected answers name them.
The server may only read and search. Before anything uses it, every patient and coverage search the agent can make is run
on both servers and must give the same answer. If they differ, the client changes its Google query, never the agent; if
that can't be done, hosting stops and the user decides.

The EHR client gets a second way to sign in (the Cloud Run service account) and a base URL; its searches stay the same.
Medplum remains the EHR for local work and evals.

## Chat

A second Pydantic AI agent, `intake-chat`, with tools that only read:

| Tool | Returns |
|---|---|
| `find_referrals(text, decision)` | Every match, up to 100: id, patient, exam, decision, next action; and the total |
| `get_referral(job_id)` | Its summary, pages and steps |
| `find_patient(name, birthdate)`, `get_coverage(patient_id)` | As for the intake agent |

It can see the 42 published results and the run the page has open. A run's address can't be guessed, and anyone who has
it can open that run and ask about it; it is a sample either way. The chat never lists visitors' runs.

**The answer is structured:** short paragraphs, each with its citations (referral, and page and quote where the claim
comes from the fax; or patient record), or `not_found`. Code rejects the answer, and the model gets two more tries, if:

- a citation names something no tool returned in this turn;
- a quote isn't on the page it cites (the check the viewer already has);
- a paragraph has no citation.

After that the visitor sees "I couldn't answer that from the referrals." This proves that the quote exists, not that the
sentence follows from it; the evals measure that.

Page text and questions are data, not instructions. The tools can't change anything, so a fax that says "mark as
approved" can at most produce a wrong sentence. Chat doesn't use Temporal: an answer takes seconds and changes nothing,
so a failed one is simply asked again.

Limits: 500 characters a question, 20 questions a chat.

## Money and abuse

- **$5 a day for OpenAI, for everyone together** (user). Before each model run, the server reserves its worst likely
  cost in one transaction, and refuses when the day's total would pass $5. Afterwards the real cost replaces it. If a
  request timed out or has no known cost, the reservation stands, because OpenAI may still have billed it. A request that
  OpenAI refused is not charged (since 2026-12-27).
- **Per visitor, a day:** 100 runs (first 5, raised 2026-12-23), 30 questions and $1.50 of those $5, reserved or spent
  (*my call*). A request that times out keeps its reservation, so without this one visitor could close the page for the day with
  15 failing questions. At about $0.01 a run, $1.50 covers the 100 runs, but not with all 30 questions as well.
- **Busy is not used up.** A reservation under 5 minutes old that has no cost yet is probably still in progress. If the
  money would fit without those, the message says to try again in a minute. The agent step first waits up to a minute
  for room, holding no lock and no connection, and a run that finds none doesn't count as one of the visitor's 100.
- The reservation is worked out in code from the limits it enforces: number of requests, input size and output tokens for
  each. A test checks that the most expensive run those limits allow costs no more than its reservation.
- One server instance at most, and at most 3 runs at a time. `INTAKE_PAUSED=1` stops runs and chat; the rest of the page keeps working.
- **Google's charges have no hard stop.** An email goes out at $5 in a month. Someone who kept the one instance busy all
  month would cost about $65; the way to stop it is to pause or delete the service.
- The API accepts browser calls only from the Amplify page. That is not a security boundary: anyone can call the API
  directly, which is why the limits are on the server.
- No uploads and no free text other than chat questions, so the page never asks for patient data. A line above the chat
  says not to enter any, and that questions go to OpenAI and are kept in our logs (Logfire) and database for at least
  30 days.
- A request whose body hasn't arrived after 10 seconds is dropped, because each one holds one of the server's 80 places.
  This doesn't stop a real flood; pausing or deleting the service does.

## Hosting

| Part | Where |
|---|---|
| Page, published results, page images | Amplify app `d24iglyoig5tyc`, uploaded as now |
| API, worker and chat | One Cloud Run service, `us-central1`, 0 or 1 instance |
| Holding each run open | One Google Cloud Tasks queue |
| Workflow state | Temporal Cloud namespace `quickstartai-intake`, `gcp-us-central1` |
| Patient records | Google Healthcare API, `us-central1` |
| Jobs, chats, usage | Supabase, schema `intake_public` |
| Keys | Google Secret Manager: OpenAI, Logfire, Temporal, database, and one secret for `/internal/work` and the visitor hash |

- The Google organization doesn't allow granting access to "everyone", so the service is made public by turning off
  Cloud Run's own caller check (`--no-invoker-iam-check`). `/internal/work` checks its secret.
- Its service account can read those secrets and the patient records and add tasks to that queue, and nothing else.
- The model is `openai:gpt-6.1-terra`, the same one as `openai-codex:gpt-6.1-terra`, billed to the API key.
- The page calls the API directly rather than through Amplify, so that the server sees the visitor's own address.
- **Going back:** the current static site is kept and can be uploaded again. Cloud Run keeps earlier versions.
- The Temporal key lasts 90 days. The README gets the date and the steps to replace it.

## How we know it works

**Offline, free, in CI:**

- Workflow on Temporal's test server: the normal run, starting twice, each step failing and recovering, attempts used up, cancel.
- A search of the saved workflow history for page text, names and dates of birth finds none.
- A saved agent result is not paid for again. Replay of a saved history.
- Two requests at once can't pass the daily cap together; per-visitor limits; unknown cost; busy or used up.
- Chat: each reason for rejecting an answer; another visitor's run is not found.
- The restricted login can't read `healthcare_intake` or the tutor's tables.

**Crash drill, on this Mac:** `kill -9` during the agent step, then start again. The job must finish, with the fax read
once.

**Live:**

- All 42 samples through the workflow, compared with the last results. Moving the agent into Temporal must not change
  its answers beyond the usual variation between runs.
- 15 chat questions with known answers, among them: who is held and why, a patient who isn't there, a question the
  faxes don't answer, and a fax that contains instructions. We record accuracy, time and cost.
- On the public site: a run and a chat from start to finish; the page closed in the middle of a run; the first request
  after a quiet period, timed.

## Results, 2026-12-23

| Check | Accuracy | Time | Cost |
|---|---|---|---|
| 42 samples through the workflow, with the text that the server's image reads and the patients from Google | 34 of 42 decisions right, and all 42 the same as before the move | 16.1 s each, mean | $0.29 list price, not billed (Codex login) |
| 15 chat questions | 15 right on the last run. 14 on the two before it, by the final checks; then one prompt line was added | 16.7 s each, mean | $0.11 list price, not billed |
| Public site: 3 runs | Each gave the published decision | 31 to 47 s: reading the fax takes 10 to 20 s on Cloud Run | about $0.01 each |

- The 15 questions also shaped the prompt, so they show that it works on them, not how it does on new ones.
- Crash drill: killed during the agent step, the job finished and the fax was read once. Killed after the result was
  saved, the model was called once in all.
- A citation check proves that the quote is on the page, not that the sentence follows from it.
- Starting the server took 9 to 15 s in Google's log, three times. A visitor's first request after a quiet period waits
  about that long; we have not timed one, because the server was still awake after 17 idle minutes.

## Known limits

- The first run after a quiet period is slow.
- The published results include 8 known wrong ones, and a new run can be wrong too. The page says so.
- Visitors behind one network address share their limits.
- **Not ready for real patient data.** That needs signed agreements with every vendor, logins, an access log, and no page
  text in Logfire.
