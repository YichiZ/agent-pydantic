# revenue

A Pydantic AI agent that answers a salesperson's questions from sales records: CRM accounts, contacts and
opportunities, field history, call transcripts, emails, meetings, chat and documents. It reads through six fixed
queries (`list_accounts`, `get_account`, `get_field_history`, `list_items`, `read_item`, `search`) and returns an
`Answer`: short text, plus each fact as a claim with the ids of the records it rests on.

- The asking user is fixed by the command, never by the model: no tool takes a user or a time.
- An answer that cites an id no tool returned is sent back to the model, so every citation is a record it read.
- The world database is opened read-only. Nothing is written or sent.
- A turn stops after 40 model requests.

The design is in [docs/revenue-agent-design.md](docs/revenue-agent-design.md) and the build plan in
[docs/revenue-agent-implementation.md](docs/revenue-agent-implementation.md).

## Data

The data is not in this repository. It is [SalesWorlds](https://huggingface.co/datasets/EndgameLabs/SalesWorlds)
v1.0.2, a gated Hugging Face dataset of one fictional company: request access there, then download it into
`agents/wip/revenue/evals/.benchmark/salesworlds/` (git-ignored), so that the tables are at
`.benchmark/salesworlds/data/<table>/test-00000-of-00001.parquet`. For example, with the Hugging Face CLI logged in:

```bash
hf download EndgameLabs/SalesWorlds --repo-type dataset --local-dir agents/wip/revenue/evals/.benchmark/salesworlds
```

Check that what you downloaded is v1.0.2. Then build the two SQLite files, once (about 20 seconds):

```bash
uv run --with pyarrow python -m agents wip.revenue load-data
```

This writes `world.sqlite`, the only file the agent opens, and `benchmark.sqlite`, the dataset's questions and
answer keys, which only an eval may open. Never commit either file, or any question text, answer key or gold
evidence from the dataset.

## Run

The default model is `openai-codex:gpt-6.1-terra`, which runs on a Codex/ChatGPT subscription through the Codex CLI
login (`~/.codex/auth.json`); `--model` takes any Pydantic AI model string, with that provider's key in `.env`. The
dataset's "now" is 2026-09-27. Ask as any user in the world, by id or email.

```bash
uv run python -m agents wip.revenue ask "Where does the Yardleigh Care deal stand?" --as nikhil.rao@holdright.example
uv run python -m agents wip.revenue ask "..." --as <user> --trace     # also print each tool call and its result size
uv run python -m agents wip.revenue chat --as nikhil.rao@holdright.example
```

`ask` answers one question. `chat` keeps one user for the session and carries the conversation across turns: a
follow-up sees the earlier turns and may cite a record one of them read. Each turn has its own 40-request limit; a
turn that fails is reported and dropped, and the chat goes on. Leave with `exit`, `quit` or Ctrl-D.

Both print the answer, each claim with its record ids, and the turn's requests, seconds and cost at API prices.
With `LOGFIRE_TOKEN` in `.env`, every run is traced to Logfire under the service `revenue`.

## Tests

```bash
uv run pytest agents/wip/revenue            # offline: a hand-written tiny world and scripted models
uv run pytest -m e2e agents/wip/revenue -s  # one live question on the real data and the default model
```

The live test spends real model use. It skips without the world database or the Codex login.

## Not built yet

- Two queries from the plan: `list_opportunities` and `list_meetings`.
- The eval runner over the dataset's questions.
- The worker runtime and the call-recap automation (`Draft` in `outputs.py` is its output type, unused so far).
