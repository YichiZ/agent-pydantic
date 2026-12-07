# RevenueBench Agent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Pydantic AI agent on gpt-6.1-terra (Codex subscription) that runs RevenueBench tasks through Harbor, in a
`baseline` and a `habits` configuration, plus a summarizer and a measured before/after comparison.

**Architecture:** Host-side Harbor agent classes (`BaselineAgent`, `HabitsAgent`) wrap one Pydantic AI `Agent` whose
only tool runs a shell command in the task container via `environment.exec`. Configs differ only in the system
prompt. Harbor's own verifier scores each trial; `summarize.py` reads Harbor's job folders.

**Tech Stack:** Python 3.13, uv, pydantic-ai 2.75 (`openai-codex:` model), harbor 0.27.0 (dev dependency), Docker,
pytest.

**Spec:** `docs/superpowers/specs/2026-12-07-revenuebench-agent-design.md`

## Global Constraints

- Code lives in `agents/revenuebench/`; branch `feat/revenuebench-agent`; worktree
  `~/code/agent-pydantic/.claude/worktrees/revenuebench-agent`.
- Model entry: `openai-codex:gpt-6.1-terra` (reads `~/.codex/auth.json`), default in `agents/revenuebench/config.yaml`.
- `harbor==0.27.0` in the `dev` dependency group only.
- Judge key: `JUDGE_API_KEY` from the main checkout's `.env` (`uv run --env-file ~/code/agent-pydantic/.env ...`).
- RevBench clone: `agents/revenuebench/evals/.benchmark/` in the main checkout, gitignored, symlinked into the
  worktree and listed in the worktree's `.git/info/exclude`. Harbor jobs: `agents/revenuebench/evals/.jobs/` in the
  main checkout, gitignored.
- Never read any task's `solution/` or `tests/` folder. Judge reports (`verifier/grading_report.json`) may be read for
  the 4 dev tasks only. Never commit task text, rubric text or judge reports.
- No task-specific rules in any prompt (no task, company, person or number names).
- Every live run (anything that calls the model or the judge) is confirmed with the user first, with its trial count.
- Offline tests call no model and no Docker (`uv run pytest agents/revenuebench`).

## Review Focus

- A command that prints megabytes (e.g. `cat` of a 600-row CSV twice): the tool result is cut to
  `OUTPUT_LIMIT_CHARS` with a note saying how much was cut. Test in Task 1.
- A command that hangs (e.g. `sleep 999`): the tool returns a timeout message instead of blocking the run. Test in
  Task 1.
- `ExecResult.stdout`/`stderr` is `None`: treated as empty, no crash. Test in Task 1.
- The run hits the request limit or the time budget: `run()` still saves the messages so far and fills the usage, and
  the trial is graded on whatever is in `/app/output`. Test in Task 3.
- A trial that errored or timed out: `summarize.py` lists it with score 0 and the exception type, never drops it
  (unlike the published leaderboard, which leaves timeouts out). Test in Task 4.

---

### Task 1: Package setup and the shell tool

**Files:**
- Modify: `pyproject.toml` (add `"harbor==0.27.0"` to `[dependency-groups].dev`), `.gitignore` (add
  `agents/revenuebench/evals/.benchmark/` and `agents/revenuebench/evals/.jobs/`)
- Create: `agents/revenuebench/__init__.py`, `agents/revenuebench/config.yaml`, `agents/revenuebench/shell.py`
- Test: `agents/revenuebench/tests/__init__.py`, `agents/revenuebench/tests/test_shell.py`

**Interfaces:**
- Produces: `run_command(environment: BaseEnvironment, command: str, timeout_sec: int = COMMAND_TIMEOUT_SEC) -> str`;
  constants `OUTPUT_LIMIT_CHARS = 20_000`, `COMMAND_TIMEOUT_SEC = 120`, `WORKDIR = '/app'`.
- `config.yaml`: same shape as `agents/browser/config.yaml`; `default: 6.1-terra-codex`; entries `6.1-terra-codex`
  (`openai-codex:gpt-6.1-terra`, name `revenuebench-agent-terra-codex`) and `6.1-terra` (`openai:gpt-6.1-terra`).

- [ ] **Step 1:** `uv add --dev harbor==0.27.0`; `uv run harbor --version` prints 0.27.0. Clone RevBench into the main
  checkout's `agents/revenuebench/evals/.benchmark/`, symlink it into the worktree, add the path to the worktree's
  `info/exclude`.
- [ ] **Step 2: Write failing tests** in `test_shell.py` with a `FakeEnvironment` whose `exec` returns a canned
  `ExecResult` and records its arguments:
  - `test_formats_exit_code_stdout_stderr`: result contains `exit code: 1`, the stdout text and the stderr text under a
    `stderr:` header (late-message banners arrive on stderr).
  - `test_runs_in_app_with_timeout`: `exec` was called with `cwd='/app'` and `timeout_sec=120`.
  - `test_truncates_long_output`: stdout of 50_000 chars → result length ≤ 20_000 + 200 and contains
    `[output cut: 30000 more characters]`.
  - `test_none_streams_are_empty`: `stdout=None, stderr=None` → no `None` in the result.
  - `test_timeout_returns_message`: `exec` raises `asyncio.TimeoutError` → result starts with
    `command timed out after 120s`.
- [ ] **Step 3:** run `uv run pytest agents/revenuebench/tests/test_shell.py -v` → FAIL (module missing).
- [ ] **Step 4:** implement `run_command` in `shell.py`; cut stdout and stderr together to the limit, keeping the
  start and the end of the output.
- [ ] **Step 5:** run the tests → PASS.
- [ ] **Step 6:** commit `feat: add revenuebench package, harbor dev dependency and shell tool`.

### Task 2: Agent factory and the two prompts

**Files:**
- Create: `agents/revenuebench/agent.py`, `agents/revenuebench/prompts.py`
- Test: `agents/revenuebench/tests/test_agent.py`

**Interfaces:**
- Consumes: `run_command` (Task 1).
- Produces: `Config = Literal['baseline', 'habits']`; `@dataclass Deps: environment: BaseEnvironment`;
  `build_agent(config: Config, model_key: str | None = None) -> Agent[Deps, str]` (one tool, `bash(command: str,
  timeout_sec: int = 120) -> str`, calling `run_command(ctx.deps.environment, ...)`); `PROMPTS: dict[Config, str]` in
  `prompts.py`; constant `REQUEST_LIMIT = 150` in `agent.py`. `defer_model_check=True` as in the browser agent.

- [ ] **Step 1: Write failing tests:**
  - `test_both_configs_share_tools_and_model`: `build_agent('baseline')` and `build_agent('habits')` have the same
    tool names (`['bash']`) and the same model string; their instructions differ.
  - `test_bash_tool_reaches_environment`: with `agent.override(model=TestModel(call_tools=['bash']))` and a
    `FakeEnvironment`, one run makes the environment record one `exec` call.
  - `test_prompts_are_general`: neither prompt contains any of the 36 task folder names (read the names from
    `evals/.benchmark/tasks` if present, else skip) nor a `$` amount.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** write `prompts.py`. `baseline`: you work in this sales workspace; read `/app/WORKSPACE.md` to learn
  who you are; do the request; save deliverables in `/app/output`; use `bash` for everything. `habits`: the baseline
  text plus the five starting habits from the spec's Prompts section, in plain words. Implement `build_agent`.
- [ ] **Step 4:** run → PASS. Commit `feat: add revenuebench agent with baseline and habits prompts`.

### Task 3: Harbor agent classes

**Files:**
- Create: `agents/revenuebench/harbor_agent.py`
- Test: `agents/revenuebench/tests/test_harbor_agent.py`

**Interfaces:**
- Consumes: `build_agent`, `Deps`, `REQUEST_LIMIT` (Task 2).
- Produces: `RevenueBenchAgent(BaseAgent)` with class attribute `CONFIG: Config`; subclasses `BaselineAgent`
  (`CONFIG='baseline'`) and `HabitsAgent` (`CONFIG='habits'`). Run with
  `-a agents.revenuebench.harbor_agent:BaselineAgent` (or `HabitsAgent`), `PYTHONPATH=.`. `name()` returns
  `revenuebench-<config>`; `version()` returns `'0.1.0'`; `setup()` does nothing. Constant
  `TIME_BUDGET_SEC = 1500` (under the tasks' 1800 s agent timeout).
- `run()` writes `self.logs_dir / 'messages.json'` (Pydantic AI `ModelMessagesTypeAdapter` JSON) and
  `self.logs_dir / 'run.json'` (`{"config", "requests", "stopped": null|"request_limit"|"time_budget"}`), and sets
  `context.n_input_tokens`, `n_cache_tokens`, `n_output_tokens`, `cost_usd` from the run's usage.

- [ ] **Step 1: Write failing tests** (use `FunctionModel` and a `FakeEnvironment`, `tmp_path` as `logs_dir`):
  - `test_run_fills_context_and_saves_messages`: after `run()`, `messages.json` and `run.json` exist,
    `context.n_input_tokens > 0`, `run.json["stopped"] is None`.
  - `test_request_limit_still_saves`: a `FunctionModel` that always calls `bash` → `run()` returns normally,
    `run.json["stopped"] == "request_limit"`, `messages.json` is non-empty.
  - `test_time_budget_still_saves`: patch `TIME_BUDGET_SEC` to 0.1 with a slow fake `exec` → `stopped ==
    "time_budget"`, messages so far saved.
  - `test_names`: `BaselineAgent.name() == 'revenuebench-baseline'`, `HabitsAgent.name() == 'revenuebench-habits'`.
- [ ] **Step 2:** run → FAIL.
- [ ] **Step 3:** implement. Use `agent.iter(...)` so messages so far survive an interruption; wrap it in
  `asyncio.timeout(TIME_BUDGET_SEC)`; catch `UsageLimitExceeded`.
- [ ] **Step 4:** run → PASS. Commit `feat: add harbor agent classes for revenuebench`.

### Task 4: Summarizer

**Files:**
- Create: `agents/revenuebench/evals/__init__.py`, `agents/revenuebench/evals/summarize.py`
- Test: `agents/revenuebench/tests/test_summarize.py`, fixture `agents/revenuebench/tests/fixtures/job/` (two
  hand-made trial folders with fake numbers and fake criterion IDs, no benchmark text)

**Interfaces:**
- Produces: `summarize(job_dir: Path) -> list[TrialRow]`; `TrialRow` dataclass: `task, config, reward, ungated,
  all_pass, critical_failed: list[str], failed_ids: list[str], agent_seconds, input_tokens, output_tokens,
  cost_usd, events_delivered: int | None, events_total: int | None, stopped, error`. `main(argv) -> int` prints a
  markdown table plus, per config, mean reward, mean reward over trials with every late message delivered, mean
  agent seconds and total cost. `python -m agents.revenuebench.evals.summarize <job_dir> [more job dirs]`.
- Sources per trial folder: `result.json` (task name, `agent_info.name` → config, `agent_execution` timing,
  `agent_result` usage, `exception_info`), `verifier/reward.txt`, `verifier/grading_report.json` (`reward`,
  `ungated_reward`, `critical_failed`, `mid_task_events`, judge criteria verdicts → failed IDs), `agent/run.json`.
  Inspect one real `grading_report.json` from the Task 5 smoke trial for the exact shape of `mid_task_events` and
  the judge verdicts before writing the parser; until then the fixture follows the field names above.

- [ ] **Step 1: Write failing tests:**
  - `test_reads_scored_trial`: fixture trial A → `reward == 0.82`, `all_pass is False`, `failed_ids == ['C3']`,
    `events_delivered == 2`, `events_total == 3`.
  - `test_errored_trial_is_kept_as_zero`: fixture trial B has `exception_info` and no `verifier/` →
    `reward == 0.0`, `error == 'AgentTimeoutError'`.
  - `test_missing_judge_cost_is_unknown`: printed table shows `unknown` in the judge-cost column.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** run → PASS.
- [ ] **Step 5:** commit `feat: add revenuebench job summarizer`.

### Task 5: Smoke trial (live; ask the user first: 1 trial)

- [ ] **Step 1:** ask the user to confirm one live trial: `baseline` on `quote-from-conflicting-sources`, 1 attempt.
- [ ] **Step 2:** run from the worktree:
  `PYTHONPATH=. uv run --env-file ~/code/agent-pydantic/.env harbor run -c agents/revenuebench/evals/.benchmark/revbench.yaml -p agents/revenuebench/evals/.benchmark/tasks/quote-from-conflicting-sources -a agents.revenuebench.harbor_agent:BaselineAgent -k 1 -n 1 -y --jobs-dir ~/code/agent-pydantic/agents/revenuebench/evals/.jobs`
  (check the exact jobs-dir flag with `harbor run --help`). Expected: a trial folder with `verifier/reward.txt`.
- [ ] **Step 3:** in `agent/messages.json`, confirm at least one `bash` result contains a late-message banner. If
  none does although `grading_report.json` shows a delivered event, change `run_command` to append the output of
  `inbox` after each command, add a test for it, and commit `fix: surface late messages in the shell tool`.
- [ ] **Step 4:** fix the summarizer parser to the real report shape if it differs; run it on the job; report the
  trial's time, tokens, API-equivalent cost and judge cost (or unknown) to the user.
- [ ] **Step 5:** add a `README.md` in `agents/revenuebench/` (what it is, how to run one task and the summarizer,
  the no-peeking rules) and an e2e test marked `e2e` that runs Step 2's command; commit
  `docs: add revenuebench agent README and e2e test`.

### Task 6: Dev baseline and diagnosis (live; ask first: 4 trials)

- [ ] **Step 1:** ask the user; run `BaselineAgent` on the 4 dev tasks (`assess-new-hire-ramp`,
  `quote-from-conflicting-sources`, `build-scoping-pricing-proposal`, `follow-up-new-prospect`), `-k 1`, `-n 2`.
- [ ] **Step 2:** read the transcripts and the dev tasks' judge verdicts. Write `agents/revenuebench/evals/runs/
  diagnosis.md`: per failed item, the agent behavior that caused it, in our own words, and the general habit that
  would prevent it. No rubric text, no task-specific facts.
- [ ] **Step 3:** commit `docs: add baseline diagnosis for revenuebench dev tasks`.

### Task 7: Habit iterations (live; ask before each round: 4 trials each, at most 3 rounds)

- [ ] **Step 1:** revise `PROMPTS['habits']` from `diagnosis.md`; each change must pass "would this help on any sales
  task?"; `test_prompts_are_general` still passes.
- [ ] **Step 2:** ask, then run `HabitsAgent` on the 4 dev tasks; summarize against the baseline job.
- [ ] **Step 3:** append the round's result and what changed to `diagnosis.md`; commit
  `feat: revise habits prompt (round N)`. Stop after 3 rounds or when a round brings no gain.

### Task 8: Held-out comparison and write-up (live; ask first: 24 trials)

- [ ] **Step 1:** ask, then run `BaselineAgent` and `HabitsAgent` on the 4 held-out tasks
  (`prepare-partner-cosell-deal`, `recommend-deal-references`, `run-economic-buyer-decision`, `write-cs-handoff`),
  `-k 3`, `-n 2`.
- [ ] **Step 2:** `summarize` both jobs. Write `agents/revenuebench/evals/runs/README.md`: setup (model, harness,
  judge, tasks, attempts), the table per config (mean gated reward, all-pass rate, mean reward over trials with every
  late message delivered, agent seconds, tokens, API-equivalent cost, judge cost or unknown), the method note (habits
  from dev-task judge feedback only, held-out untouched), and the caveats (4 tasks, 3 attempts, one judge).
- [ ] **Step 3:** commit `docs: add revenuebench held-out results`.
