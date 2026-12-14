# Revenue agent, first build: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan
> task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the first version of `agents/revenue/`: chat over SalesWorlds through six fixed queries, plus a
Rox-style worker runtime that runs one automation, call recap.

**Architecture:** SalesWorlds tables are loaded once into a SQLite file. Plain query functions read it; thin
wrappers expose them to one Pydantic AI agent that returns a cited `Answer`. The runtime keeps each automation run
as rows in a second SQLite file and advances it one turn per worker claim, logging every tool call before it runs.

**Tech stack:** Python 3.13, pydantic-ai 2.75.0, stdlib `sqlite3` with FTS5, pytest. `pyarrow` only inside the
loader.

**Spec:** [`revenue-agent-design.md`](revenue-agent-design.md). Section 2 defines the first build.

## Global constraints

- Work in the worktree `.claude/worktrees/revenue-agent-research`. **Do not commit, stash, reset or switch branch.**
- No new project dependency. `pyarrow` is imported inside `load()` only and supplied with `uv run --with pyarrow`.
- Never import from `agents.archive.collections` or `agents.browser`. Copy a pattern if you need it.
- Offline tests call no model and no network, and never read `evals/.benchmark/`. They use the tiny world from Task 1.
- Never write benchmark question text, answer keys or gold evidence into any tracked file, test or log line.
- Repo style: single quotes, 120 columns, type hints, frozen dataclasses or frozen Pydantic models, no mutation of
  inputs, functions under 50 lines, files under 400 lines, errors raised with a clear message and never swallowed.
- Run tests with `uv run pytest agents/revenue -q`. They must pass before a task is reported done.
- A live model call needs the owner's yes first. No task in this plan makes one except where it says so.
- Paths below are relative to `agents/revenue/` unless they start with `agents/`.

## Review focus

Inputs the spec implies but does not spell out. Each has a test in the task named.

1. `search` is given text with FTS operators or punctuation (`"`, `AND`, `-`, `:`): returns rows or an empty page,
   never raises. (Task 2)
2. A user whose role has scope rule `none` asks for `mine`: an empty page, not an error. (Task 2)
3. `read_item` on a 300-turn call with no bounds: returns at most 60 turns and says it was cut. (Task 2)
4. The model returns an `Answer` that cites an id no tool returned: rejected with a retry naming the ids. (Task 3)
5. A call with no linked account produces an event: the automation saves no draft and ends as `done` with a
   reason. (Task 6)

## Files

```
agents/revenue/
  __init__.py
  cli.py              load-data, ask, eval, run
  data.py             build_world, load, connect, constants
  outputs.py          Claim, Answer, Draft
  queries.py          Ctx, Page, NotFound, the six queries, scope
  agent.py            MODEL, Deps, the Agent, run_ask
  agent_tools.py      model-facing wrappers for the six queries
  automations.py      events from the world, call-recap instructions, run_events
  runtime/
    __init__.py
    store.py          tables, add_event, claim, transcript, tool-call log, release
    worker.py         run_turn, run_until_idle, ModelStep, Reply
    faults.py         Faults, Crash
    pydantic_step.py  ModelStep backed by the real agent
    queue.py          save_draft, list_drafts
  evals/
    __init__.py
    run.py            eval command
    judge.py          Verdict, judge
    dev_set.json      14 question ids
    runs/README.md    scores, time, cost
  tests/
    __init__.py, conftest.py, tiny_world.py, test_*.py
```

## Order

Task 1 runs alone. Tasks 2, 4 and 5 then run in parallel; they share no files. Task 3 follows Task 2. Task 6 is last.

---

### Task 1: Loader, outputs and the tiny world

**Files:** create `__init__.py`, `data.py`, `outputs.py`, `cli.py`, `tests/__init__.py`, `tests/conftest.py`,
`tests/tiny_world.py`, `tests/test_data.py`.

**Produces**

```python
# data.py
NOW = '2026-09-27T23:59:59-07:00'
WORLD_TABLES = ('users', 'teams', 'roles', 'accounts', 'contacts', 'opportunities', 'contact_roles', 'account_team',
                'activities', 'tasks', 'field_history', 'calendar', 'calls', 'emails', 'chat', 'documents', 'links')
BENCHMARK_TABLES = ('questions', 'answer_keys', 'gold_evidence', 'absences')
BENCHMARK_DIR = Path(__file__).parent / 'evals' / '.benchmark'
WORLD_DB = BENCHMARK_DIR / 'world.sqlite'
BENCHMARK_DB = BENCHMARK_DIR / 'benchmark.sqlite'

def build_world(conn: sqlite3.Connection, tables: Mapping[str, Sequence[Mapping[str, Any]]]) -> None
def load(source_dir: Path = BENCHMARK_DIR / 'salesworlds' / 'data', world_db: Path = WORLD_DB,
         benchmark_db: Path = BENCHMARK_DB) -> dict[str, int]      # table name -> row count
def connect(path: Path, read_only: bool = True) -> sqlite3.Connection   # row_factory = sqlite3.Row

# outputs.py  (frozen Pydantic models)
class Claim:  text: str; source_ids: list[str]
class Answer: text: str; claims: list[Claim]; abstained: bool = False
class Draft:  kind: Literal['call_recap']; subject_id: str; body: str; source_ids: list[str]

# tests/conftest.py
@pytest.fixture
def world() -> sqlite3.Connection        # in-memory, built from tiny_world.TABLES
```

**Rules for `build_world`**

- One SQLite table per input table, same name, same column names. A scalar column keeps its value. A list or
  struct column is stored as JSON text. `id` is the primary key.
- `call_turns(call_id, idx, speaker_id, speaker_label, internal, start_ms, end_ms, text)`, one row per turn.
- `item_accounts(item_id, account_id)` from `links` rows whose `subject_id` starts with `acc_`, plus each
  document's own `account_id`.
- FTS5 table `search_index(item_id UNINDEXED, kind UNINDEXED, part UNINDEXED, at UNINDEXED, text)`. Rows: each
  email (`subject` and `text`), each chat message, each document (`title` and `text`), and each call in chunks of 20
  turns with `part` set to `'<first idx>-<last idx>'`. `kind` is `call`, `email`, `chat` or `document`. `at` is the
  item's timestamp.
- Indexes on every `*_id` column used for joins and on `links(item_id)`, `links(subject_id)`.

**Tiny world** (`tests/tiny_world.py`, `TABLES: dict[str, list[dict]]`), invented data, same column names as the
real tables. It must hold: one company; two teams; six users (two account executives with scope rule `owner`, an
account manager with `account_team`, a sales manager with `reports` who manages one executive, a revenue chief with
`all`, an integration user with `none`); six roles matching; four accounts across the two executives; three
opportunities, one closed; four contacts; one call of 300 turns and one of 12; five emails in two threads; two chat
messages; two documents; six field-history rows for one opportunity; one calendar entry before `NOW` and one
after; links tying calls, emails and meetings to accounts; one call with no link at all; and one email dated after
`NOW`. Export named ids as constants (`ALICE`, `BOB`, `MANAGER`, `CHIEF`, `BOT`, `ACME`, `LONG_CALL`, ...), so later
tests read clearly.

- [ ] **Step 1:** Write `tests/tiny_world.py` and `tests/conftest.py`.
- [ ] **Step 2:** Write `tests/test_data.py`: every world table exists with the tiny row counts; a struct column
  round-trips through `json.loads`; `call_turns` has 312 rows; `search_index` finds a word planted in turn 250 of
  the long call and returns `part == '240-259'`; `item_accounts` has the document's account; `connect` on a
  read-only file refuses an `INSERT`.
- [ ] **Step 3:** Run `uv run pytest agents/revenue/tests/test_data.py -q`. Expect failures on import.
- [ ] **Step 4:** Implement `data.py` and `outputs.py`. `load()` reads each table's
  `<name>/test-00000-of-00001.parquet` with `pyarrow.parquet`, writes world tables through `build_world`, and
  writes the four benchmark tables to `benchmark_db` with nested columns as JSON text.
- [ ] **Step 5:** Implement `cli.py` with `main(argv: Sequence[str] | None = None) -> int` and one subcommand,
  `load-data`, which calls `load()` and prints the row counts. Unknown subcommand: message on stderr, return 2.
- [ ] **Step 6:** Run the tests. Expect pass.
- [ ] **Step 7:** Run `uv run --with pyarrow python -m agents revenue load-data`. Expect `calls 600`, `emails 2945`,
  `accounts 307`, `questions 67`, and both `.sqlite` files under `evals/.benchmark/`. Report the file sizes.

---

### Task 2: The six queries

**Files:** create `queries.py`, `tests/test_queries.py`.

**Consumes:** the world schema and the `world` fixture from Task 1.

**Produces**

```python
Scope = Literal['mine', 'team', 'company']
Kind = Literal['call', 'email', 'meeting', 'chat', 'activity', 'document']

@dataclass(frozen=True)
class Ctx: db: sqlite3.Connection; user_id: str; now: str = NOW

class Page(TypedDict): rows: list[dict[str, Any]]; truncated: bool
class NotFound(ValueError): ...

def accounts_in_scope(ctx: Ctx, scope: Scope) -> frozenset[str] | None       # None means every account
def list_accounts(ctx, scope: Scope = 'mine', name_contains: str | None = None, type: str | None = None,
                  limit: int = 50) -> Page
def get_account(ctx, account_id: str) -> dict[str, Any]       # keys: account, contacts, opportunities
def get_field_history(ctx, record_id: str, limit: int = 100) -> Page
def list_items(ctx, account_id: str, kinds: Sequence[Kind] | None = None, since: str | None = None,
               limit: int = 50) -> Page
def read_item(ctx, item_id: str, from_turn: int = 0, to_turn: int | None = None) -> dict[str, Any]
def search(ctx, need: str, account_id: str | None = None, kinds: Sequence[Kind] | None = None,
           limit: int = 10) -> Page
```

**Rules**

- "Mine" by the asking user's role `scope_rule`: `owner` is accounts they own; `account_team` is accounts where
  they are on `account_team` with `until` empty or later than `now`; `reports` is accounts owned by users whose
  `manager_id` is them; `sourced` is accounts of opportunities with `sourced_by_id` equal to them; `all` is every
  account; `none` is no account.
- "Team" is accounts owned by any user with the asker's `team_id`; for a `reports` role it equals "mine".
  "Company" is every account. There is no visibility wall: `get_account`, `list_items`, `read_item` and `search`
  work on any account.
- Hide anything dated after `ctx.now`: calls by `recorded_at`, emails and chat by `sent_at`, documents by
  `filed_at`, activities by `occurred_at`, field history by `changed_at`. Calendar entries are hidden only when
  `available_at` is after `now`, so already-scheduled future meetings show.
- Every row in every result has an `id`. `list_items` rows are headers only: `id`, `kind`, `at`, `title`, and for a
  call `turns` and `duration_ms`; newest first.
- `read_item` picks the table from the id prefix (`call_`, `msg_`, `doc_`, `mtg_`, and whatever prefixes chat and
  activities use in the data). A call returns at most 60 turns, with `from_turn`, `to_turn`, `total_turns` and
  `truncated`. An email returns its whole thread, oldest first. Unknown id or prefix raises `NotFound`.
- `search` turns `need` into a safe FTS5 query: keep word characters, drop the rest, join the words with `OR`,
  rank with `bm25`. Rows: `id`, `kind`, `part`, `at`, `account_ids`, and a snippet of at most 300 characters.
- `limit` above 200 or below 1 raises `ValueError`. Emails exist once per mailbox copy; `list_items` and `search`
  return one row per distinct `(thread_id, sent_at, sender_id)`.

- [ ] **Step 1:** Write `tests/test_queries.py`. One test per rule above, plus: each of the six scope rules gives
  the expected account set for "mine"; the three Review focus cases 1 to 3; the email dated after `NOW` never
  appears; `truncated` is true exactly when rows were cut; `read_item(LONG_CALL, 250, 255)` returns turns 250 to
  255.
- [ ] **Step 2:** Run them. Expect failures.
- [ ] **Step 3:** Implement `queries.py`. Split helpers into `scope.py` if the file would pass 400 lines.
- [ ] **Step 4:** Run `uv run pytest agents/revenue -q`. Expect pass.
- [ ] **Step 5:** Against the real `WORLD_DB`, with the senior account executive as the user, time each query once
  and report any slower than 200 ms.

---

### Task 3: The agent and `ask`

**Files:** create `agent.py`, `agent_tools.py`, `tests/test_agent.py`; modify `cli.py`.

**Consumes:** Task 2's queries, `Answer` from Task 1.

**Produces**

```python
MODEL = 'openai-codex:gpt-6.1-terra'
MAX_REQUESTS = 40

@dataclass(frozen=True)
class Deps: ctx: Ctx

@dataclass(frozen=True)
class AskResult: answer: Answer; requests: int; cost_usd: float; seconds: float; messages: list[ModelMessage]

agent: Agent[Deps, Answer]                       # defer_model_check=True, so importing needs no login
async def run_ask(question: str, ctx: Ctx, model: Model | str | None = None) -> AskResult
def tool_ids(messages: Sequence[ModelMessage]) -> frozenset[str]     # every 'id' value in every tool result
TOOLS: tuple[Tool, ...]                          # in agent_tools.py, one per query, same names
```

**Rules**

- Each wrapper takes `RunContext[Deps]` and the query's own arguments, never a user or `now`. Its docstring is the
  model-facing description. `NotFound` and `ValueError` become `ModelRetry` with the message.
- Instructions tell the model: who is asking (name, title, role), today's date, what "mine" and "team" mean, to
  read before answering, to cite a record id for every claim, and to abstain when the records do not answer.
- An output validator rejects, with `ModelRetry` naming the ids, any `Answer` whose `source_ids` are not all in
  `tool_ids(ctx.messages)`. An abstained answer may have no claims.
- `run_ask` uses `UsageLimits(request_limit=MAX_REQUESTS)`, measures wall time, and reads cost from
  `result.usage`, reporting `0.0` when the model has no known price.
- `ask "<question>" --as <user id or email>` prints the answer text, then each claim with its ids, then requests,
  seconds and cost. An unknown user is an error on stderr and exit code 2.

- [ ] **Step 1:** Write `tests/test_agent.py` with a scripted `FunctionModel`: a run that calls two tools then
  answers returns that `Answer`; no tool has a `user` or `now` parameter in its schema; Review focus case 4 gets a
  retry and then succeeds on a corrected answer; an abstained answer passes; a 41-request script raises
  `UsageLimitExceeded`; `ask` with an unknown user returns 2.
- [ ] **Step 2:** Run. Expect failures.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `uv run pytest agents/revenue -q`. Expect pass.
- [ ] **Step 5:** Stop. Do not run `ask` against the live model; the owner starts the first live run.

---

### Task 4: Eval runner and judge

**Files:** create `evals/__init__.py`, `evals/judge.py`, `evals/run.py`, `evals/dev_set.json`,
`evals/runs/README.md`, `tests/test_eval.py`; modify `cli.py` (add `eval`).

**Consumes:** `Answer`, `BENCHMARK_DB`, `connect` from Task 1. It takes the agent as a function, so it does not wait
for Task 3:

```python
AskFn = Callable[[str, str], Awaitable[AskResult]]     # (question text, user id) -> result
```

Define a local Protocol for the fields of `AskResult` it reads (`answer`, `requests`, `cost_usd`, `seconds`).

**Produces**

```python
JUDGE_MODEL = 'anthropic:claude-sonnet-5-5'
class Verdict(BaseModel, frozen=True): score: Literal[0, 0.5, 1]; reason: str
async def judge(question: str, answer: Answer, key: Mapping[str, Any], model=None) -> tuple[Verdict, float]
async def run_eval(ask: AskFn, question_ids: Sequence[str], judge_fn=judge, save: bool = False) -> list[Trial]
```

**Rules**

- `dev_set.json` holds 14 question ids: for each of the 7 values of `job`, the two questions with the smallest
  `id`. Build it once from `BENCHMARK_DB` and store ids only.
- One judge prompt for every question. It gets the question, the answer text and claims, and the key's claims with
  their weights. Score 1 when every required claim is met and no wrong claim is stated, 0.5 when some required
  claims are met and no wrong claim is stated, otherwise 0. For the abstain question, 1 only if the answer abstained.
- A trial that raises (usage limit, model error) scores 0 and records the error class; the run continues.
- Each `Trial` records question id, job, asker persona, score, requests, seconds, agent cost and judge cost.
- `eval` prints one line per question and the totals: mean score, total seconds, agent cost (labelled notional),
  judge cost. `--all` runs the 67; `--question` picks ids; `--save` appends one JSON line per trial with the full
  judge reason to `evals/.reports/<date>.jsonl`. Nothing else writes question or key text anywhere.
- `runs/README.md` starts with a short header saying each run records accuracy, time and cost, and has no runs yet.

- [ ] **Step 1:** Write `tests/test_eval.py` with a stub `AskFn`, a stub judge and a tiny in-memory benchmark
  table: totals are right; a raising trial scores 0 and the next still runs; `--save` writes one line per trial;
  `dev_set.json` has 14 distinct ids and nothing but ids; the judge prompt builder includes every required claim
  and never the gold evidence.
- [ ] **Step 2:** Run. Expect failures.
- [ ] **Step 3:** Implement. Judge cost is priced from token counts with `genai_prices.calc_price`.
- [ ] **Step 4:** Run `uv run pytest agents/revenue -q`. Expect pass. Do not call the live judge.

---

### Task 5: Runtime core

**Files:** create `runtime/__init__.py`, `runtime/store.py`, `runtime/worker.py`, `runtime/faults.py`,
`runtime/queue.py`, `tests/test_runtime.py`, `tests/test_runtime_faults.py`.

**Consumes:** nothing from other tasks. It is tested with a scripted model step and counting tools.

**Produces**

```python
# store.py   (each worker has its own connection to one SQLite file; every function is one transaction)
class StaleEpoch(Exception): ...
@dataclass(frozen=True)
class Claim: agent_id: str; epoch: int
@dataclass(frozen=True)
class ToolState: kind: Literal['RUN', 'INTERRUPTED', 'DONE']; result: Any = None
def create(conn) -> None
def add_event(conn, event_id: str, automation: str, subject_id: str, payload: Mapping[str, Any]) -> bool
def claim(conn, worker_id: str, now: float, lease_seconds: float = 60) -> Claim | None
def transcript(conn, agent_id: str) -> list[dict[str, Any]]
def append(conn, claim: Claim, entries: Sequence[Mapping[str, Any]]) -> None
def begin_tool_call(conn, claim: Claim, call_id: str, name: str, args: Mapping[str, Any]) -> ToolState
def end_tool_call(conn, claim: Claim, call_id: str, result: Any) -> None
def release(conn, claim: Claim, status: Literal['ready', 'done', 'failed'], reason: str = '') -> None

# worker.py
@dataclass(frozen=True)
class ToolCall: call_id: str; name: str; args: dict[str, Any]
@dataclass(frozen=True)
class Reply: tool_calls: tuple[ToolCall, ...] = (); output: dict[str, Any] | None = None
ModelStep = Callable[[list[dict[str, Any]]], Awaitable[Reply]]
ToolFn = Callable[[Claim, dict[str, Any]], Awaitable[Any]]
INTERRUPTED = {'status': 'INTERRUPTED', 'message': 'This call started earlier and did not finish. It was not '
               'run again. Check what happened before deciding whether to call it again.'}
MAX_TURNS = 30
async def run_turn(conn, worker_id: str, model: ModelStep, tools: Mapping[str, ToolFn], now: Callable[[], float],
                   faults: Faults = NO_FAULTS) -> bool          # False when nothing was claimable
async def run_until_idle(...same...) -> int                     # turns run

# faults.py
class Crash(Exception): ...
POINTS = ('after_claim', 'after_model_reply', 'after_tool_begin', 'after_tool_run', 'before_release')
@dataclass(frozen=True)
class Faults: crash_at: frozenset[str] = frozenset(); pause_at: Mapping[str, asyncio.Event] = ...

# queue.py
def save_draft(conn, claim: Claim, draft: Mapping[str, Any]) -> dict[str, Any]     # epoch-checked insert
def list_drafts(conn, agent_id: str) -> list[dict[str, Any]]
```

**Rules**

- Tables: `agents(agent_id, automation, subject_id, status, epoch, worker_id, leased_until, turns, reason)`,
  `events(event_id primary key, agent_id, payload, consumed)`, `transcript(agent_id, seq, entry)`,
  `tool_calls(agent_id, call_id, name, args, state, result)`, `review_queue(item_id, agent_id, kind, subject_id,
  body, source_ids, created_epoch)`. One agent per event: `agent_id` equals `event_id`.
- `add_event` returns `False` and writes nothing when the event id exists.
- `claim` picks one agent that is `ready`, or `running` with `leased_until` before `now`; sets it `running`, raises
  its epoch by one and sets the lease, all in one `BEGIN IMMEDIATE` transaction.
- Every write function compares `claim.epoch` with the row inside its transaction and raises `StaleEpoch` on a
  mismatch, writing nothing. `save_draft` does the same.
- `begin_tool_call` returns `RUN` after inserting a `started` row, `INTERRUPTED` when a `started` row with no
  result exists, or `DONE(result)` when a finished row exists.
- One turn is either the model step or the tool calls of the last reply, never both:
  - If the transcript is empty or ends with tool results, call `model`, append the reply, release as `ready`.
  - If it ends with a reply holding tool calls, run each through `begin_tool_call`. `RUN`: call the tool, then
    `end_tool_call`. `INTERRUPTED`: use `INTERRUPTED` as its result and mark the call finished. `DONE`: reuse the
    result. Append the results, release as `ready`.
  - If it ends with a reply holding `output`, mark the event consumed and release as `done`.
- An unknown tool name or a tool that raises gives the model an error result; it does not crash the worker.
- An agent whose `turns` reaches `MAX_TURNS` is released as `failed` with a reason.
- A fault point in `crash_at` raises `Crash` there, leaving the rows as they are. A point in `pause_at` awaits
  that event.

- [ ] **Step 1:** Write `tests/test_runtime.py`: a scripted two-tool run ends `done` with one queue item; a
  duplicate event is refused; two events both finish; `MAX_TURNS` gives `failed`; a tool that raises gives an error
  result and the run finishes; an unknown tool likewise.
- [ ] **Step 2:** Write `tests/test_runtime_faults.py`, using a temporary file database and two connections:
  - For each of the five `POINTS`: worker A crashes there, time moves past the lease, worker B runs until idle.
    Assert the event is consumed, the agent is `done`, the queue holds exactly one item, and the counting tool ran
    at most once.
  - Crash at `after_tool_begin`: the model's next transcript holds the `INTERRUPTED` result for that call.
  - Stall: worker A pauses at `after_tool_run`, the lease expires, worker B finishes, then A resumes. Assert A's
    next write raises `StaleEpoch`, the queue still holds one item, and the epoch is 2.
  - A stale `save_draft` writes nothing.
- [ ] **Step 3:** Run. Expect failures.
- [ ] **Step 4:** Implement.
- [ ] **Step 5:** Run `uv run pytest agents/revenue -q` ten times in a row. Expect ten passes; report any flake.

---

### Task 6: Call-recap automation

**Files:** create `automations.py`, `runtime/pydantic_step.py`, `tests/test_automations.py`; modify `cli.py`
(add `run`).

**Consumes:** `agent`, `TOOLS`, `Deps` (Task 3); `Ctx`, queries (Task 2); the runtime (Task 5); `Draft` (Task 1).

**Produces**

```python
RUNTIME_DB = BENCHMARK_DIR / 'runtime.sqlite'
def call_events(world, since: str, until: str) -> list[Event]       # one per call recorded in the window
def model_step(ctx: Ctx, model: Model | str | None = None) -> ModelStep
def runtime_tools(world_ctx: Ctx, runtime_conn) -> dict[str, ToolFn]   # six queries + save_draft + list_drafts
async def run_events(events, user_id: str, workers: int = 2, model=None) -> RunReport
```

**Rules**

- `call_events` gives each event the id `call_recap:<call id>`, the call's first linked account as `subject_id`
  (or `''`), and `at` equal to `recorded_at`. Events are processed in `at` order, and each run's `Ctx.now` is its
  event's `at`, so the agent cannot read anything later.
- **First step is a spike, in the scratchpad, not the repo:** on pydantic-ai 2.75.0, find the smallest way to get
  one model response for a stored transcript with the agent's tool definitions and `Draft` as the output type.
  Try `pydantic_ai.direct.model_request` with the agent's tool definitions first. Report which works before
  writing `pydantic_step.py`. The transcript entries stored by the runtime must round-trip to Pydantic AI
  messages.
- The call-recap instructions tell the agent: read the call named in the event, write a recap of what was agreed,
  what is owed and by whom, cite the call id and any other record used, save it once with `save_draft`, and call
  `list_drafts` first if a previous `save_draft` came back `INTERRUPTED`.
- An event with an empty `subject_id` ends `done` with reason `no linked account` and saves no draft.
- `run --since <date> --until <date> [--limit N] --as <user>` creates `RUNTIME_DB` if missing, adds the events, runs
  the workers, and prints per event: status, turns, drafts saved; then totals with time and notional cost.

- [ ] **Step 1:** Do the spike and report.
- [ ] **Step 2:** Write `tests/test_automations.py` with a scripted model: `call_events` on the tiny world returns
  the calls in the window in order; a full run saves one draft citing the call id; Review focus case 5; running
  the same events twice saves no second draft; the agent's `now` equals the event's `at`.
- [ ] **Step 3:** Run. Expect failures.
- [ ] **Step 4:** Implement.
- [ ] **Step 5:** Run `uv run pytest agents/revenue -q`. Expect pass. Do not run `run` against the live model.

---

## After the tasks

The owner decides on the first live runs, in this order: one `ask`, then `eval` on the development set, then `run`
on three calls. Each records accuracy, time and cost in `evals/runs/README.md`.
