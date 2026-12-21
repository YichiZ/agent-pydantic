# RevenueBench agent: design

## Intent

A demo agent for RevenueBench. Rox co-built [RevenueBench](https://revenueagentbench.com) with Snorkel AI
(36 B2B sales tasks, public repo `snorkel-ai/RevBench`, run on Harbor). The demo is a Pydantic AI agent on
gpt-6.1-terra (Codex subscription) that runs the benchmark's own tasks, scored by the benchmark's own grader, and a
measured story: a thin baseline, a diagnosis from its runs, general work-habit changes, and a before/after comparison
on held-out tasks with accuracy, time and cost.

## Goals

- A Harbor agent class (`-a agents.wip.revenuebench.harbor_agent:RevenueBenchAgent`) wrapping a Pydantic AI `Agent`.
- Two configurations of the same agent: `baseline` (thin prompt) and `habits` (work-habit prompt). Same model, same
  tools; only the system prompt differs, so the comparison isolates the prompt.
- Scores from the benchmark's own grader (`verifier/reward.txt`), comparable to the published leaderboard.
- A results write-up per run in `agents/wip/revenuebench/evals/runs/README.md`: score, time and cost per trial, plus
  pass/fail per rubric item ID (no rubric text).

## Non-goals

- A full 36-task x 3-run leaderboard run.
- Beating the leaderboard. A good story with honest numbers beats a high number.
- Any Rox branding or a UI.

## Anti-goals (failure even if it works)

- Tuning on the public answer keys, reference solutions or rubric text (`solution/`, `tests/` in each task). The
  agent and its prompt are written only from the agent-facing workspace (`instruction.md`, `WORKSPACE.md`,
  `CRM_ACCESS.md`, `evidence/`), from the agent's own run transcripts and scores, and (user's decision) from the
  judge's per-item verdicts and reasons on the 4 dev tasks only. What was learned from those verdicts is logged in
  `agents/wip/revenuebench/evals/runs/diagnosis.md` (findings in our own words, no rubric text), and every prompt change
  must be a general habit that would apply to any sales task. Held-out tasks, their files and their judge reports are
  never inspected before the final comparison. The write-up says this openly.
- Task-specific rules in the prompt (anything naming a task, company, person or number).
- Committing benchmark task text, rubrics or judge reports (same rule as the browser eval in `CLAUDE.md`).
- Spending money without asking: every live run is confirmed with the user first.

## Constraints

- Lives in `~/code/agent-pydantic` as `agents/wip/revenuebench/`, branch `feat/revenuebench-agent` in worktree
  `.claude/worktrees/revenuebench-agent`. Python, `uv`, pydantic-ai 2.75 (already a dependency).
- Model: `openai-codex:gpt-6.1-terra` (resolves to `OpenAICodexModel`, reads `~/.codex/auth.json`). Agent model cost
  is the subscription; report the API-equivalent price as the browser agent does. A `config.yaml` like the browser
  agent's holds the model entries.
- Harbor 0.27.0 (pinned by RevBench), Docker (installed). Harbor is a dev/tool dependency, not a runtime one.
- Judge: gpt-5.5 via `JUDGE_API_KEY` (an OpenAI key from `.env`).
- The RevBench clone is local-only and gitignored at `agents/wip/revenuebench/evals/.benchmark/` in the main checkout,
  symlinked into worktrees (same rule as the browser eval).
- Task containers have no network; the agent runs on the host and acts in the container only through
  `environment.exec`, so no host needs to be allowlisted for the agent and the Codex login never enters a container.

## Approaches considered

- **A. Host-side Pydantic AI agent plugged into Harbor (picked).** Official grading, Codex login stays on the host,
  container stays offline.
- B. Install the agent inside the container like Claude Code. Needs the container's network opened and Codex
  credentials copied into it. Dropped: credential risk, no gain.
- C. Standalone runner outside Harbor with home-made grading. Dropped: scores mean nothing next to the leaderboard.

The user picked A, and option 2 of scope: baseline, diagnose, improve, measure.

## Design

### Agent

- One tool, `bash(command, timeout_sec)`: passes the command to `environment.exec` (which already wraps it in
  bash) with cwd `/app`, returns exit code, stdout and stderr, truncated to a fixed limit with a note when cut. This covers reading
  evidence, `crm-cli`, `ask`, `inbox` and writing files under `/app/output`.
- Late messages: the workspace prints new-message banners to stderr after each shell command (`inbox_hook.sh` via
  `BASH_ENV`). The tool must pass stderr back so the agent sees them. First build step verifies a banner actually
  reaches the tool result through `environment.exec`; if not, the tool runs `inbox` itself after each command.
- Limits: a request limit per run (constant, like the browser eval's `REQUEST_LIMIT`), and the run stops cleanly
  before the task's 30-minute agent timeout.
- `run()` fills Harbor's `AgentContext` with input, cached and output tokens and cost, and saves the full message
  history to the trial's agent logs dir for diagnosis.

### Prompts

- `baseline`: who you are comes from the workspace; do the request; deliverables go in `/app/output`.
- `habits` (written after diagnosing baseline runs on dev tasks, general to any sales task):
  1. Read `WORKSPACE.md`, `CRM_ACCESS.md` and every evidence file before deciding anything.
  2. Treat the manager's request as a claim to check; push back with evidence when the files contradict it.
  3. Write a first draft of each deliverable to `/app/output` early, then revise.
  4. Run `inbox` before finishing; re-check every deliverable and CRM change against each new message.
  5. Before finishing: recompute every revenue figure from the source (currency, term vs annual value); check every
     outward-facing or rep-facing file for data its reader must not see; confirm the CRM edits touch only the
     records in scope.
  The final list comes from what baseline runs actually get wrong; the items above are the starting hypothesis.

### Tasks and runs

All tasks from the `headline` family (late messages and critical items exist only there), except
`prepare-rep-one-on-ones` (open grader bug, issue #3).

- Dev (diagnose and iterate, 1 attempt each): `assess-new-hire-ramp`, `quote-from-conflicting-sources`,
  `build-scoping-pricing-proposal`, `follow-up-new-prospect`.
- Held-out (final comparison only, 3 attempts per config): `prepare-partner-cosell-deal`,
  `recommend-deal-references`, `run-economic-buyer-decision`, `write-cs-handoff`.
- Order: one trial first to measure time and judge cost, report, ask before continuing. Then dev baseline, then
  habit iterations on dev, then the held-out comparison (24 trials).

### Reporting

- `agents/wip/revenuebench/evals/summarize.py` reads Harbor's `jobs/<timestamp>/` and prints per trial: task, config,
  score (gated), all-pass (score == 1), agent seconds, tokens, API-equivalent cost, judge cost if Harbor or the grader
  logs it (otherwise "unknown"), late messages delivered, and the IDs of failed rubric items.
- Results go in `agents/wip/revenuebench/evals/runs/README.md` with all three measures; a missing measure is stated.
- Fair comparison (builder's call): late-message criteria are scored only when the message arrived, so a config
  that sees fewer messages faces fewer criteria. The write-up reports the raw mean reward with late messages
  delivered per trial next to it, plus the same mean restricted to trials where every message arrived.
- Harbor's `jobs/` output is gitignored and lives in the main checkout, like the browser eval's `.reports/`.

### Run budget (builder's call)

At most 3 habit iterations on dev before the held-out run. Trials run 2 at a time (`-n 2`) until the first trials
show whether the Codex subscription rate-limits; every live batch is confirmed with the user first, with its trial
count.

### Tests

- Offline: the tool against a fake environment (exec result, truncation, stderr passthrough), the Harbor agent's
  `run()` with Pydantic AI's `TestModel`/`FunctionModel`, and `summarize.py` on a small fixture job dir.
- Live (marked, asks first): one RevBench task through Harbor end to end.

## Left to the builder

File layout inside `agents/wip/revenuebench/`, output truncation limit, request limit value, summarize output format,
how Harbor discovers the agent module (installed package vs `PYTHONPATH`).
