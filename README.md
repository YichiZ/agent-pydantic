# agent-pydantic

Independent AI agents built with [Pydantic AI](https://pydantic.dev/docs/ai/overview/), one package each
under `agents/`. Each agent keeps its own data, evals, tests and docs in its package.

Every agent in this repo uses the Pydantic AI framework. An agent built on another framework does not
belong here.

## Agents

- [`collections`](agents/collections/README.md): a collections agent for accounts receivable (reminders, cash
  application, disputes and deductions), with its eval set and baseline.
- [`browser`](agents/browser/README.md): an interactive agent you chat with in the terminal; it browses the web in a real browser.
- [`chat_topic_clustering`](agents/chat_topic_clustering/README.md): ingests chat conversations, embeds them, clusters
  them with k-means and has a Pydantic AI agent label each cluster; topics and semantic search over HTTP. Needs Postgres.
- [`revenue`](agents/revenue/README.md): answers a salesperson's questions from CRM records, calls and emails, citing
  the records each fact rests on; one question at a time or as a chat.

## Run

Needs [uv](https://docs.astral.sh/uv/) and Python 3.13. Live runs need `ANTHROPIC_API_KEY` in a `.env`
at the repo root (`cp .env.example .env`, then fill it in), or for the browser and revenue agents' default model
a Codex CLI login; the tests do not call a model.

```bash
uv run python -m agents                              # list the agents
uv run python -m agents collections -h               # an agent's commands
uv run python -m agents collections run --list       # e.g. the collections agent's events
uv run python -m agents collections eval --trials 4  # e.g. the collections agent's eval set, pass^4
uv run python -m agents browser                      # e.g. chat with the browser agent
uv run python -m agents revenue chat --as <user>      # e.g. chat with the revenue agent as one of its users
uv run pytest                                        # every agent's offline tests
```

## Add an agent

1. Create `agents/<name>/` with an `__init__.py`; keep its data, evals, tests and docs inside it. Build
   the agent with Pydantic AI.
2. Add `agents/<name>/cli.py` (or, for a one-file agent, `agent.py`) with
   `main(argv: Sequence[str] | None = None) -> int`. It gets the arguments after `python -m agents <name>`,
   and `python -m agents` lists it from then on.
3. Put its tests in `agents/<name>/tests/` with an `__init__.py`, so their module names do not collide with
   another agent's; `uv run pytest` collects them.
