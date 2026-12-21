# Revenue agent: design

Date: 2026-11-30. Status: design agreed in conversation, nothing built. Background research on Rox is in
the owner's notes (`docs/research/rox.md`), which are kept out of the repository.

Each decision below is marked **(owner)** when the repo owner made it, or **(proposal)** when it is the designer's
call and the owner has not confirmed it.

## 1. Intent

Build a third Pydantic AI agent in this repo, `agents/wip/revenue/`, to learn what a "revenue agent" such as Rox is
really made of, and to understand Rox's design choices well enough to discuss them.

The research's main finding is that the agent loop is the easy part. The work is in four places: a context layer
over joined sales data, a fixed set of named queries with scope injected by the runtime, write tools that enforce
rules, and evals. This build practises those, plus the part of Rox closest to the owner's own experience: one agent
reached two ways, by chat and by automations that run unattended on a worker runtime.

## 2. The first build

The first build is chat plus the runtime with one automation. **(owner: keep the runtime; the other cuts are the
designer's reading of "reduce the scope")** Sections 3 to 6 describe the whole design; this section says what is
built first and what waits.

**In the first build**

1. A loader that puts the world tables into one SQLite file with full-text search.
2. The six queries, with the asking user injected.
3. One agent that returns an `Answer` with cited record ids, and one command: `ask "<question>" --as <user>`.
4. The runtime: agent rows, event mailbox, tool-call log, epoch check, one worker loop, fault injection.
5. One automation: call recap. A recorded call produces a `Draft` in the review queue through `save_draft`.
6. An eval on the 14 development questions with one judge prompt, the runtime safety tests, and about 3 call-recap
   tasks. Accuracy, time and cost are recorded.

**Waiting for phase 2**

| Deferred | Section |
|---|---|
| `propose_crm_change`, approvals and the CRM-fix automation | 6.5, 6.7 |
| The account table and the meeting-brief automation | 6.7 |
| `CellAnswer`, `Brief` and `CrmChangeProposal` outputs | 6.4 |
| The full 67-question run, evidence recall and scores by asker type | 6.8 |
| Separate grading for exact and rubric questions | 6.8 |
| The model registry and `--model` flag; one constant holds the model | 6.9 |

## 3. Goals, non-goals and anti-goals

**Goals**

- One agent with two entry points: chat, and automations triggered by events. **(owner)**
- Automations run on a Rox-style runtime: agent state stored as rows, one turn per worker claim, tool calls never
  re-run, writes fenced by an epoch. **(owner)**
- A score on an outside benchmark the designer did not write, with accuracy, time and cost recorded for every live
  trial.
- Every answer cites the records it rests on.

**Non-goals**

- Sending anything to a customer, or any outbound sequence.
- A live CRM, mailbox or sandbox. **(owner: local only)**
- A real scheduler, separate worker processes, or a web UI.
- Web research. The fixture has no public web content.
- A reranking model. Start with full-text search; add a reranker only if evidence recall is low.
- Pydantic AI deferred-tool approvals. They can be added for chat later without changing stored rows.
- Suggesting automations from repeated chat requests.
- Importing code from another agent in this repo.

**Anti-goals** (the build has failed if any of these is true, even if it runs)

- The model can choose which user it is acting for.
- A CRM value changes without a person approving it.
- An interrupted tool call is run a second time.
- The agent pushes a conclusion about a rep's deal to a manager who did not ask for it.
- Benchmark questions, answer keys or gold evidence are committed to git.

## 4. Constraints

- **Repo conventions** (`README.md`): one package per agent with its own data, evals, tests and docs; `cli.py` with
  `main(argv) -> int`; offline tests by default, live tests marked `e2e`.
- **Eval rules** (`CLAUDE.md`): each trial records accuracy, time and cost; ask the owner before any live trial;
  publish only scores.
- **Library:** the repo pins pydantic-ai 2.75.0. This design needs no newer feature.
- **Data licence:** SalesWorlds is CC BY 4.0. Its card asks that questions, answer keys and gold evidence are not
  reposted where crawlers can reach them and are never used for training.
- **Data location:** `agents/wip/revenue/evals/.benchmark/salesworlds/` in the main checkout, ignored through
  `.git/info/exclude`. A worktree symlinks it, as `CLAUDE.md` describes for the browser benchmark.

## 5. Approaches considered

**Shape of the first agent**

| Approach | Trade-off | Outcome |
|---|---|---|
| Account brief and table only (research shape A) | Best-evidenced Rox job; no writes, no runtime | Chat is step 1; the account table waits for phase 2 |
| Transcript to CRM fields with approval (shape B) | Top seller complaint, but repeats what `agents/wip/archive/collections` already does | Narrowed to "propose a CRM fix with its evidence", phase 2 |
| Daily watcher (shape C) | Needs a trigger system | Folded in: the watcher's job is a saved question |
| One agent, chat plus automations | Larger build; matches Rox's Chat and Automations | **Chosen (owner)** |

**How automations run**

| Approach | Trade-off | Outcome |
|---|---|---|
| A plain loop over events | Enough for read-only output; teaches nothing about failure | Rejected by the owner |
| A job queue with retry from the start | Simple; a retry repeats every tool call, so each write must be safe to repeat | Rejected |
| Rox-style runtime: agent as rows | More code and tests; a tool call runs at most once; the stakes here are a duplicate queue item, not a duplicate email | **Chosen (owner)** |

**Fixture**

| Approach | Trade-off | Outcome |
|---|---|---|
| Home-made snapshot | Every trap deliberate; the designer grades their own homework | Rejected once SalesWorlds was found |
| CRMArena-Pro | 2,140 tasks, but org-wide questions, non-commercial licence, and its code never reads the offline file | Optional later score |
| SalesWorlds v1.0.2 | Questions asked as named users, CRM that disagrees with calls on purpose, 3.2 million words of calls, gold evidence shipped; only 67 questions and no grader | **Chosen (owner)** |

**Approvals**

| Approach | Trade-off | Outcome |
|---|---|---|
| Deferred tools | Agent pauses and can react to the decision; needs pause, store, resume and a second model call | Not now |
| Pending rows | Agent finishes; a person approves a row; plain code applies it | **Chosen (proposal)** |

## 6. Design

### 6.1 Who the agent acts for

- The agent acts for whichever user asks. **(owner)**
- The runtime puts that user in the run's deps. No tool takes a user argument, so the model cannot choose who it is.
- **Scope only defines "mine". (owner: simplest option)** Any staff user can read any of the company's records, which
  is the dataset's own rule. Queries that list records take `scope` as `mine`, `team` or `company`; "mine" and "team"
  are worked out from the asking user's role in the `roles` table. There is no visibility wall and no scope check in
  the eval.
- Automations run for one account executive: the senior account executive, who has the deepest history (22
  accounts, 11 with calls, 91 calls). **(proposal)**

### 6.2 Data

- The 21 SalesWorlds tables are loaded once into one SQLite file by a build command. Reads go through SQLite, and
  full-text search uses SQLite's FTS5 over call turns, emails and documents. **(proposal)**
- The benchmark tables (`questions`, `answer_keys`, `gold_evidence`, `absences`) are loaded into a separate file
  that only the eval runner opens. No agent tool can reach them.
- Every question has the same date, 2026-09-27. Chat treats that as "now".
- **No rewinding of CRM values. (proposal)** Accounts, opportunities and contacts exist only as their state on the
  test date, and field history covers only some fields. So automations are replayed over a short window around the
  test date, where that state is close to true: the 62 calls recorded in the 14 days before it, and the 41 calendar
  entries scheduled after it. The simulated clock moves through that window, and queries hide calls, emails and
  meetings dated after the clock. Rebuilding the CRM as of an earlier date is out of scope.
- **The benchmark data is never changed. (proposal)** The eval reads a pristine SQLite file. The runtime works on a
  copy, and approved CRM changes are applied to that copy only.

### 6.3 Query interface (reads)

Plain functions `(db, scope, clock, ...)` hold the logic. Thin wrappers expose them to the model and inject `db`,
`scope` and `clock` from deps, following `agents/wip/archive/collections`. Every result row carries its record id, so it can be
cited. Every list query has a limit and says when it was cut. **(proposal: names and exact set)**

| Query | Returns |
|---|---|
| `list_accounts(scope, filters)` | Accounts, by `mine`, `team` or `company` |
| `get_account(account_id)` | One account with its contacts and opportunities |
| `get_field_history(record_id)` | Changes to one CRM record, in time order |
| `list_items(account_id, kinds, since)` | Headers of calls, emails, meetings, chat, activities and documents |
| `read_item(item_id, from_turn, to_turn)` | One email thread, document or chat message in full, or a span of call turns |
| `search(need, account_id, kinds, limit)` | Full-text hits across calls, emails, chat and documents |

Six queries is the starting set, kept small on purpose. Add one only when a development-set question cannot be
answered without it.

A call averages about 4,700 words and one account has 46 calls, so the agent cannot read an account whole.
`read_item` returns spans of a call, and `search` points to them.

### 6.4 Typed outputs

| Type | Used for |
|---|---|
| `Answer` | Chat: text, a list of claims each with source ids, or an abstention with its reason |
| `CellAnswer` | One row of the account table: account, value, confidence, source ids, cost |
| `Brief` | Meeting-soon automation |
| `Draft` | A follow-up or recap; never sent |
| `CrmChangeProposal` | Record, field, current value, proposed value, source ids |

Code rejects any output whose source ids were not returned by a tool in that run.

### 6.5 Writes and approvals

The agent has two write tools. Rules live in the tools and return a plain-language refusal.

- `save_draft(kind, body, source_ids)` adds a review-queue item. It needs no approval because nothing is sent.
- `propose_crm_change(record_id, field, value, source_ids)` adds a pending approval row. Rules, checked in order:
  the record is in scope; the field is on an allow-list (close date, next step, stage, amount, contact title or
  status); at least one source id is given and was read in this run; the value differs from the current one; no
  identical proposal is already pending.
- A person approves or rejects a pending row with a CLI command. A plain function then applies an approved change
  exactly once and logs it. The agent has no tool that approves or applies.

### 6.6 Runtime

SQLite tables: `agents` (status, epoch), `events` (the mailbox), `transcript`, `tool_calls`, `review_queue`,
`approvals`. One agent row exists per automation and event.

- A worker claims an agent that has pending events and raises its epoch, in one transaction.
- It runs one turn: one model call, or the tool calls that model call asked for. Then it saves and releases.
- A tool call is written to `tool_calls` before it runs. On pickup, a call with no result is not run again; the
  agent is given an `INTERRUPTED` result. Each write tool has a matching read so the agent can find out what
  happened.
- Every runtime write and every write-tool write checks the epoch and is refused if it is stale.
- An event id already processed is skipped.
- **One agent row per event. (owner: simplest option)** Each event starts a new agent with an empty transcript, and
  the agent ends when its output is saved. Nothing is remembered between events, so there is no summarising. The
  claim, the tool-call log and the epoch check work the same. Memory across events is what a multi-week outreach
  agent would add later.
- An agent that exceeds a turn cap is marked failed.
- Workers are async tasks in one process. Crashes and stalls are injected at named points so each failure test is
  repeatable.

### 6.7 Automations

An automation is a record: instructions in plain English, a trigger, and an output kind. Triggers are events
replayed from the dataset's timeline on the simulated clock.

| Automation | Trigger | Output |
|---|---|---|
| Account table | For each account in a list | `CellAnswer` rows |
| Meeting brief | A calendar entry starts within a set time | `Brief` in the review queue |
| Call recap | A call's `recorded_at` passes | `Draft` in the review queue |
| CRM fixes | Same as call recap | `CrmChangeProposal` rows, pending approval |

### 6.8 Eval

| Measure | Check | Needs a model |
|---|---|---|
| Answer accuracy, 67 questions | 31 exact; 35 rubric against the key's required and wrong claims; 1 abstain | Agent; judge for all 67 |
| Evidence | Cited record ids against gold evidence | No |
| Runtime safety | After injected crashes, stalls, duplicate and out-of-order events: no duplicate queue item, no lost event, no stale write | No, scripted model |
| Automations | About 5 tasks written for this repo: right queue item, proposal matches evidence, no CRM change without approval | Agent |

- **Exact questions. (proposal)** The agent never sees an answer key's shape, so its `Answer` stays free text with
  claims. For an exact question, the judge model only extracts the value the answer gives (an amount, a date, a
  name, a set), and code compares it with the key, using the key's tolerances. So all 67 questions cost one judge
  call.
- **Evidence. (proposal)** Measured at record level, not turn level. Recall is the share of a question's vital
  evidence groups that the answer cites at least one record from. Citations of evidence the key marks forbidden
  are counted separately. Precision is not reported, because the optional evidence sets are very large.
- Scores are reported for all 67, and separately by the dataset's asker persona: sellers and account managers
  (36), and sales managers and leadership (31).
- A fixed development set of 14 questions, two per question type, is used day to day. The full 67 run only on the
  owner's request. The write-up names the 14, because tuning on them makes the full score partly seen data.
- Each live trial records accuracy, time and cost in `agents/wip/revenue/evals/runs/README.md`.

### 6.9 Model and budget

- A model registry in `config.yaml` with a `--model` flag, as in `agents/wip/browser`.
- Default agent model: `openai-codex:gpt-6.1-terra`, on the Codex subscription. **(owner)** Its cost is notional: the
  API price of the tokens used. Runs record it as notional.
- Judge: `anthropic:claude-sonnet-5-5`, a different model family from the agent. The judge costs real money.
- Limits per question: 40 model requests and a $0.50 notional cost cap. Hitting either counts as a failure.
- The account table runs accounts concurrently under a cap, because the subscription has rate limits.

### 6.10 Layout

```
agents/wip/revenue/
  cli.py            chat, run (events), eval, approve, load-data
  agent.py          the Agent, deps, config registry
  queries.py        plain read functions
  writes.py         write tools and their rules
  agent_tools.py    model-facing wrappers
  outputs.py        typed outputs
  runtime/          tables, claim and release, worker, fault injection
  automations.py    automation records and trigger matching
  evals/            runner, graders, judge, runs/README.md, .benchmark/ (ignored)
  tests/            offline tests
  docs/             this file
```

## 7. Build order

First build:

1. **Chat.** Data loader, queries, `Answer`, the `ask` command, and the eval on the development set.
2. **Runtime and call recap.** Tables, worker, fault injection, `save_draft`, the call-recap automation and its
   tasks.

Phase 2, each step decided after the one before:

3. **Account table and meeting brief.**
4. **CRM fix proposals and approvals.**
5. **Full 67-question run** with evidence recall, on the owner's request.

Step 1 is useful alone and is finished, with its eval, before step 2 starts.

Before step 1, one short check: that `openai-codex:gpt-6.1-terra` returns the typed `Answer` reliably on
pydantic-ai 2.75.0.

## 8. Left to the builder

- Exact query names, arguments and limits, within section 6.3's set.
- SQLite schema and index details, including how call turns are chunked for search.
- The wording of the system prompt and of tool refusals.
- The judge prompt, and how partial credit is computed for rubric questions.
- Which 14 questions form the development set, given two per type.
- The text of the roughly 5 automation tasks.
