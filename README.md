<div align="center">

# agent-pydantic

**Agents graded like production systems: accuracy, time and cost on every trial, with 95% intervals.**

Built with [Pydantic AI](https://ai.pydantic.dev/) by [Yichi Zhang](https://github.com/YichiZ): ex-CTO FlashCut, ex-Google.

[![CI](https://github.com/YichiZ/agent-pydantic/actions/workflows/ci.yml/badge.svg)](https://github.com/YichiZ/agent-pydantic/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
[![Pydantic AI](https://img.shields.io/badge/built%20with-Pydantic%20AI-E92063)](https://ai.pydantic.dev/)
![1,000+ offline tests](https://img.shields.io/badge/offline%20tests-1%2C000%2B-brightgreen)
[![uv](https://img.shields.io/badge/packaged%20with-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Agents](#the-agents) · [Scoreboard](#scoreboard) · [Quickstart](#quickstart) · [How it works](#how-every-agent-is-built) · [Add an agent](#add-an-agent)

</div>

---

Most agent demos stop at "it worked once." Every agent here comes with an eval that reports three numbers for each
trial: **accuracy**, **time** and **cost**. A change counts only if it holds up on all three, and the logs record
the misses along with the wins.

## Start here

| | What it shows | Evidence |
|---|---|---|
| **[intake](agents/intake/README.md)** (flagship) | Signed webhooks and email → Postgres → Celery workers run a Pydantic AI agent that matches each event to a client, and flags ambiguity instead of guessing | 7 service tests on real Redis, Postgres and Celery; [design](agents/intake/docs/implementation-plan.md). Retries and failure handling are [next](agents/intake/README.md#status) |
| **[revenuebench](agents/revenuebench/README.md)** | A sales agent on a public benchmark | RevBench mean reward 0.69 (0.58–0.79) vs. 0.75 on the leaderboard for the same model; not distinguishable at n=36 |
| **[browser](agents/browser/README.md)** | A web agent across all 200 BU Bench tasks | mean 0.38 (0.35–0.42), every trial logged |

The other agents are experiments and benchmarks built on the same harness.

## Scoreboard

Every row gives the sample size, a 95% interval, and something to compare against. Intervals are a bootstrap over
tasks for mean scores and Wilson intervals for pass rates. With 4 trials or fewer, the row gives the range of the
trials instead. Each result links to its run log, which has the caveats in full.

### Public benchmarks

| Agent | Benchmark | n | Result (95% interval) | Compared with | Cost | Run log |
|---|---|---|---|---|---|---|
| **revenuebench** | [RevBench](https://github.com/snorkel-ai/RevBench), all 36 sales tasks | 36 tasks × 1 trial | mean reward **0.69** (0.58–0.79) | Leaderboard entry for the same model: 0.75 (mean of 3 runs, max effort). Gap per task: −0.06 (−0.14 to +0.03), so **not distinguishable** at this n | $0.08 per task, notional* (leaderboard $0.38) | [runs/README.md](agents/revenuebench/evals/runs/README.md) |
| **browser** | [BU Bench V2.1](https://github.com/browser-use/benchmark), all 200 tasks | 200 tasks × 1 trial | mean **0.38** (0.35–0.42) | No reference agent on these tasks yet. Bot-blocking explains little: 0.36 on the 109 tasks a keyword match flags as blocked vs. 0.41 on the rest | $0.036 per task, notional*, plus $0.022 judge | [full-benchmark.md](agents/browser/evals/runs/full-benchmark.md) |
| **browser** | BU Bench, one task (`bu2-052`) | 4 trials per model | gpt-6.1-terra mean **0.90** (range 0.82–1.00) | Sonnet 5.5: mean 0.71 (range 0.60–0.86). Not like-for-like: 3 of the Sonnet trials ran under a lower request limit | Sonnet about 22× terra | [runs/README.md](agents/browser/evals/runs/README.md) |

\* Cost is the API list price of the tokens used; these runs were billed to a ChatGPT subscription. Judge costs were
paid.

Two caveats for RevBench: the 4 held-out tasks were run in this round, so later prompt changes have no unseen test
set; and our trial used medium reasoning effort, the leaderboard's max.

### Our own eval sets

These eval sets were written in this repo. They catch regressions; they are not comparable to anyone else's
numbers.

| Agent | Eval | n | Result (95% interval) | Compared with | Run log |
|---|---|---|---|---|---|
| **chat_topic_clustering** | Search queries, rewritten over 4 rounds to be harder | 100 queries | **82%** found in top 10 (73–88%) | Keyword search 15% (9–23%), hybrid 67% (57–75%) on the same queries | [runs/README.md](agents/chat_topic_clustering/evals/runs/README.md) |

Smaller regression sets for [intake](agents/intake/evals/realistic/README.md) and [tutor](agents/tutor/README.md#evals)
live in each agent's README; they have no baseline to compare against.

## The agents

| | Agent | What it does | Stack |
|---|---|---|---|
| 🌐 | [**browser**](agents/browser/README.md) | Chat in your terminal with an agent that browses the web in a real Chromium. | Playwright, `pydantic-ai-harness` |
| 💼 | [**revenue**](agents/revenue/README.md) | Answers a salesperson's questions from CRM records, calls and emails. Every claim cites the records it rests on, and the agent cannot cite a record it never read. | SQLite, read-only tools |
| 📈 | [**revenuebench**](agents/revenuebench/README.md) | A one-tool shell agent for RevBench's 36 sales tasks, run by Harbor in Docker. | Harbor, Docker |
| 📥 | [**intake**](agents/intake/README.md) | Ingests phone webhooks and emails, keeps every raw event, and works out which client each one belongs to. If two clients fit, it says so and does not guess. | Celery, Redis, Postgres, Vite |
| 🧭 | [**chat_topic_clustering**](agents/chat_topic_clustering/README.md) | Embeds and clusters chat conversations, then has an LLM name each topic. Topics and semantic search are served over HTTP. | pgvector, k-means, FastAPI |
| 📚 | [**tutor**](agents/tutor/README.md) | A study partner for your own PDFs and saved web pages. It answers with page-level citations, quizzes you on your weakest sections, and has a web app. | Supabase, React, Daytona |
| 🗄️ | [collections](agents/archive/collections/README.md) *(archived)* | An accounts-receivable agent that sends reminders, applies cash and handles disputes, with an event-driven eval set. | Pydantic Evals |

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Python 3.13.

```bash
git clone https://github.com/YichiZ/agent-pydantic && cd agent-pydantic
uv sync
uv run pytest                      # 1,000+ offline tests; no API key, no model calls
uv run python -m agents            # list the agents
uv run python -m agents browser    # chat with the browser agent
```

For live runs, put an API key in `.env`:

```bash
cp .env.example .env               # then add ANTHROPIC_API_KEY and/or OPENAI_API_KEY
uv run python -m agents browser --model sonnet-5.5
uv run python -m agents revenue chat --as <user>
```

Or log in with the [Codex CLI](https://github.com/openai/codex): the default model for most agents runs on a ChatGPT
subscription.

Each agent's README covers its own data, services and eval commands.

## How every agent is built

```mermaid
flowchart LR
    U[You / an event] --> A[Pydantic AI Agent]
    A -->|typed tool calls| T[Narrow tools<br/>read-only by default]
    T --> A
    A -->|validated output| O[Typed answer<br/>with citations]
    O --> V{Output validator}
    V -- bad citation or shape --> A
    O --> E[Eval harness]
    E --> J[Benchmark judge]
    J --> S[(Accuracy · Time · Cost<br/>recorded in runs/README.md)]
```

A few rules hold across the repo:

- **Typed end to end.** Tools take and return Pydantic models, and outputs are validated. A wrong answer goes back
  to the model to fix; it does not reach the user.
- **Tools are narrow.** Agents read through a small set of fixed queries. Identity and time come from the command,
  never from the model.
- **Graded, not guessed.** Evals use the benchmark's own judge where one exists and record every trial. Benchmark
  task text, rubrics and judge reports are never committed, only scores and met or violated per item.
- **Offline by default.** Scripted models (Pydantic AI's `FunctionModel`) drive the test suite, so `uv run pytest` is
  free and fast. Live and service tests are opt-in with `-m e2e` and `-m services`.
- **One package per agent.** Each agent's data, evals, tests and docs live in `agents/<name>/`, and one CLI finds them
  all.

## Repository layout

```
agents/
  __main__.py          # `python -m agents <name>`: finds every agent with a cli.py or agent.py
  <name>/
    agent.py           # the Pydantic AI Agent
    cli.py             # main(argv) -> int
    evals/             # eval runner; runs/README.md is the scoreboard history
    tests/             # offline tests (scripted model)
    docs/              # design notes and plans
web/tutor/             # React web app for the tutor
supabase/functions/    # Edge Functions for the tutor web app
```

## Add an agent

1. Create `agents/<name>/` with an `__init__.py`. Build the agent with Pydantic AI; an agent on another framework
   does not belong here.
2. Add `agents/<name>/cli.py` (or `agent.py` for a one-file agent) with
   `main(argv: Sequence[str] | None = None) -> int`. From then on `python -m agents` lists it.
3. Put its tests in `agents/<name>/tests/` with an `__init__.py`, and `uv run pytest` collects them.
4. Give it an eval that records accuracy, time and cost in `evals/runs/README.md`.

## Built with

[Pydantic AI](https://github.com/pydantic/pydantic-ai) · [Pydantic Evals](https://ai.pydantic.dev/evals/) ·
[Logfire](https://pydantic.dev/logfire) · [Playwright](https://playwright.dev/) · [pgvector](https://github.com/pgvector/pgvector) ·
[Celery](https://docs.celeryq.dev/) · [Harbor](https://pypi.org/project/harbor/) · [Supabase](https://supabase.com/)

## License

[MIT](LICENSE).
