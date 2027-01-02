<div align="center">

# agent-pydantic

**Agents graded like production systems: accuracy, time and cost on every trial, with 95% intervals.**

Built with [Pydantic AI](https://ai.pydantic.dev/) by [Yichi Zhang](https://github.com/YichiZ): co-founded FlashCut, ex-Google.

[![CI](https://github.com/YichiZ/agent-pydantic/actions/workflows/ci.yml/badge.svg)](https://github.com/YichiZ/agent-pydantic/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-3776AB?logo=python&logoColor=white)
[![Pydantic AI](https://img.shields.io/badge/built%20with-Pydantic%20AI-E92063)](https://ai.pydantic.dev/)
![1,000+ offline tests](https://img.shields.io/badge/offline%20tests-1%2C000%2B-brightgreen)
[![uv](https://img.shields.io/badge/packaged%20with-uv-DE5FE9)](https://docs.astral.sh/uv/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Showcase](#showcase) · [Quickstart](#quickstart) · [How it works](#how-every-agent-is-built) · [Work in progress](#work-in-progress) · [Add an agent](#add-an-agent)

</div>

---

Two agents built to the bar of a shipped product: a **tutor** for your own books, live on the web, and a **referral
intake** agent that checks patients and insurance in a FHIR EHR. Each comes with an eval that reports three numbers
for every trial, **accuracy**, **time** and **cost**, and the logs record the misses along with the wins.

## Showcase

### 📚 Tutor: a study partner for your own books, live on the web

[Live app](https://www.lifeopsapp.com) · [README](agents/tutor/README.md)

<img src="agents/tutor/docs/chat.png" alt="A tutor answer with citation chips" width="720">

- Your own projects, each with a Knowledge Base: the Agentic System Design course to start, plus the PDFs and web
  links you add, indexed in the background (a Supabase Edge Function fetches each link).
- Answers only from those sources, with citation chips naming the section and page and follow-up chips after each
  reply. Quiz mode asks one question at a time, favouring the sections you know least, with I don't know, Hint and
  End quiz buttons. Learn (Beta) is a Socratic tutoring session on one chapter: a diagnostic, a skill map of
  levels 0–5 kept in the conversation, and a final assessment.
- Shipped as a product: a React app with Supabase Auth, Storage and Edge Functions, and the agent server in a Daytona
  sandbox. The agent's database role may run a fixed set of Postgres functions and nothing else. Free-plan limits
  (100 messages and 2 new projects a month, 25 MB of knowledge base and 25 MB of files) and a daily clean-up job that
  deletes accounts idle 45 days, after a warning email, keep it on Supabase's free tier.
- Evals: the right section in the top 6 for 19 of 20 questions (76–99%) in 0.25 s; answers right in 5 of 6 cases
  (44–97%). These sets are small: they catch regressions, they do not prove reliability. Playwright tests cover the
  web app.

### 🏥 Intake: imaging referrals checked against the EHR

[Live app](https://priorclear.lifeopsapp.com) (sign-in for staff only) · [README](agents/intake/README.md) ·
[How it works](agents/intake/docs/how-it-works.md) · [Design](agents/intake/docs/design.md)

```
referral (fax or email PDF) ─► intake agent ─► summary for the intake coordinator
                                   ├─ search_patients(name, dob)    → Medplum FHIR Patient
                                   ├─ get_coverage(patient_id)      → Medplum FHIR Coverage
                                   ├─ payer_rule(payer, procedure)  → prior-auth rules table
                                   └─ check_criteria(payer, cpt, facts) → insurer's published criteria, in code
```

- Reads a scanned referral with OCR, finds the patient over FHIR R4, the standard health-records API, in a local
  [Medplum](https://www.medplum.com/) EHR loaded with Synthea patients, and checks their coverage on the received date and whether the payer needs prior auth, and which
  documents.
- Writes a Markdown summary that ends in `READY`, `NEEDS REVIEW` or `MISSING DOCUMENTS` with the next action, and
  quotes the referral page for every value it used.
- Every event is one Logfire trace: model calls, tool calls, FHIR requests, tokens and cost.
- A staff app with a dashboard, a work queue and a viewer. The viewer shows the summary next to the fax; clicking a quote
  highlights it on the page. In the queue a person takes a referral and records the decision.
- For Aetna's lumbar spine and knee MRI, the model reads the facts with quotes and code compares them with the insurer's
  published criteria. Code refuses `READY` unless they are met. That is not a promise of approval.
- Evals: 42 synthetic referrals. On 38 of them, three runs each, the criteria check cut wrong `READY`s from 27 to 12 of 84
  runs, while good referrals held back went from 8 to 9 of 30. Every check passed in 71 of 114 runs (59 before), at
  a median of 14 s and $0.006 per referral at list price. The set is small, made up, and was in view while the check was built.
- It began as a baseline where the model makes every decision. Each iteration moves one decision out of the model and
  into code, and the same cases show whether it helped; the criteria check is the first.

## Quickstart

You need [uv](https://docs.astral.sh/uv/) and Python 3.13.

```bash
git clone https://github.com/YichiZ/agent-pydantic && cd agent-pydantic
uv sync
uv run playwright install chromium # a browser for the tutor's tests
uv run pytest                      # 1,000+ offline tests; no API key, no model calls
uv run python -m agents            # list the agents
```

Live runs log in with the [Codex CLI](https://github.com/openai/codex) (`codex login`): the default model runs on a
ChatGPT subscription. For the intake agent, start Medplum first ([providers/medplum](providers/medplum/README.md)),
then:

```bash
uv run python -m agents.intake run agents/intake/events/
```

The tutor needs Supabase and an OpenAI key for embeddings; [its README](agents/tutor/README.md) covers setup, or try
the [live app](https://www.lifeopsapp.com).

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
- **One package per agent.** Each agent's data, evals, tests and docs live in its own package, and one CLI finds them
  all.

## Repository layout

```
agents/
  __main__.py          # `python -m agents <name>`: finds every agent with a cli.py or agent.py
  tutor/  intake/      # the showcase agents
  wip/                 # agents in progress, run as `python -m agents wip.<name>`
  <name>/
    agent.py           # the Pydantic AI Agent
    cli.py             # main(argv) -> int
    evals/             # eval runner; runs/README.md is the scoreboard history
    tests/             # offline tests (scripted model)
    docs/              # design notes and plans
providers/medplum/     # local FHIR EHR with Synthea patients, for the intake agent
web/tutor/             # React web app for the tutor
web/intake/            # React staff app for intake: dashboard, work queue and viewer
supabase/functions/    # Edge Functions for the tutor web app
```

## Work in progress

`agents/wip/` holds agents that are not at the showcase bar yet. Most run the same harness against public benchmarks,
so its numbers can be checked against someone else's.

| | Agent | What it does | Stack |
|---|---|---|---|
| 🌐 | [**browser**](agents/wip/browser/README.md) | Browses the web in a real Chromium; run on all 200 BU Bench tasks. | Playwright, `pydantic-ai-harness` |
| 📈 | [**revenuebench**](agents/wip/revenuebench/README.md) | A one-tool shell agent for RevBench's 36 sales tasks, run by Harbor in Docker. | Harbor, Docker |
| 💼 | [**revenue**](agents/wip/revenue/README.md) | Answers a salesperson's questions from CRM records; every claim cites a record the agent read. | SQLite, read-only tools |
| 🧭 | [**chat_topic_clustering**](agents/wip/chat_topic_clustering/README.md) | Clusters chat conversations into named topics, with semantic search over HTTP. | pgvector, k-means, FastAPI |
| 🗄️ | [collections](agents/wip/archive/collections/README.md) *(archived)* | An accounts-receivable agent with an event-driven eval set. | Pydantic Evals |
| 🗄️ | [intake v0](agents/wip/archive/intake_v0/README.md) *(archived)* | Ingests phone webhooks and emails and works out which of 600 look-alike clients each belongs to. | Celery, Redis, Postgres, Vite |

<details>
<summary>Scoreboard</summary>

Every row gives the sample size, a 95% interval, and something to compare against. Intervals are a bootstrap over
tasks for mean scores and Wilson intervals for pass rates. With 4 trials or fewer, the row gives the range of the
trials instead. Each result links to its run log, which has the caveats in full.

#### Public benchmarks

| Agent | Benchmark | n | Result (95% interval) | Compared with | Cost | Run log |
|---|---|---|---|---|---|---|
| **revenuebench** | [RevBench](https://github.com/snorkel-ai/RevBench), all 36 sales tasks | 36 tasks × 1 trial | mean reward **0.69** (0.58–0.79) | Leaderboard entry for the same model: 0.75 (mean of 3 runs, max effort). Gap per task: −0.06 (−0.14 to +0.03), so **not distinguishable** at this n | $0.08 per task, notional* (leaderboard $0.38) | [runs/README.md](agents/wip/revenuebench/evals/runs/README.md) |
| **browser** | [BU Bench V2.1](https://github.com/browser-use/benchmark), all 200 tasks | 200 tasks × 1 trial | mean **0.38** (0.35–0.42) | No reference agent on these tasks yet. Bot-blocking explains little: 0.36 on the 109 tasks a keyword match flags as blocked vs. 0.41 on the rest | $0.036 per task, notional*, plus $0.022 judge | [full-benchmark.md](agents/wip/browser/evals/runs/full-benchmark.md) |
| **browser** | BU Bench, one task (`bu2-052`) | 4 trials per model | gpt-6.1-terra mean **0.90** (range 0.82–1.00) | Sonnet 5.5: mean 0.71 (range 0.60–0.86). Not like-for-like: 3 of the Sonnet trials ran under a lower request limit | Sonnet about 22× terra | [runs/README.md](agents/wip/browser/evals/runs/README.md) |

\* Cost is the API list price of the tokens used; these runs were billed to a ChatGPT subscription. Judge costs were
paid.

Two caveats for RevBench: the 4 held-out tasks were run in this round, so later prompt changes have no unseen test
set; and our trial used medium reasoning effort, the leaderboard's max.

#### Our own eval sets

These eval sets were written in this repo. They catch regressions; they are not comparable to anyone else's
numbers.

| Agent | Eval | n | Result (95% interval) | Compared with | Run log |
|---|---|---|---|---|---|
| **chat_topic_clustering** | Search queries, rewritten over 4 rounds to be harder | 100 queries | **82%** found in top 10 (73–88%) | Keyword search 15% (9–23%), hybrid 67% (57–75%) on the same queries | [runs/README.md](agents/wip/chat_topic_clustering/evals/runs/README.md) |

</details>

## Add an agent

1. Create `agents/wip/<name>/` with an `__init__.py`. Build the agent with Pydantic AI; an agent on another framework
   does not belong here. It moves up to `agents/<name>/` once it reaches the showcase bar.
2. Add a `cli.py` (or `agent.py` for a one-file agent) with `main(argv: Sequence[str] | None = None) -> int`. From
   then on `python -m agents` lists it.
3. Put its tests in its `tests/` folder with an `__init__.py`, and `uv run pytest` collects them.
4. Give it an eval that records accuracy, time and cost in its `evals/runs/README.md`.

## Built with

[Pydantic AI](https://github.com/pydantic/pydantic-ai) · [Pydantic Evals](https://ai.pydantic.dev/evals/) ·
[Logfire](https://pydantic.dev/logfire) · [Medplum](https://www.medplum.com/) · [Playwright](https://playwright.dev/) ·
[pgvector](https://github.com/pgvector/pgvector) · [Celery](https://docs.celeryq.dev/) · [Harbor](https://pypi.org/project/harbor/) ·
[Supabase](https://supabase.com/)

## License

[MIT](LICENSE).
