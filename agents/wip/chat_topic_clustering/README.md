# chat_topic_clustering

Mini chat-analytics pipeline: ingest chat messages, embed each conversation, cluster the embeddings, label the clusters, and query topics and semantic search over HTTP.

## Setup

```sh
docker compose -f agents/wip/chat_topic_clustering/docker-compose.yml up -d   # Postgres + pgvector on localhost:5433
echo 'OPENAI_API_KEY=sk-...' >> .env   # repo-root .env; embeddings
codex login                                # Codex CLI login, used for cluster labels
uv sync
```

`seed-wildchat` is meant to run once on a fresh database. `reset-db` (or `docker compose ... down -v`) wipes it: destructive, it deletes all rows and transcripts.

Cluster labels use your Codex CLI login read-only; if it's stale, run any `codex` command first so the CLI refreshes it.

## Run

```sh
uv run python -m agents wip.chat_topic_clustering init-db                       # create tables if missing (safe to re-run)
uv run python -m agents wip.chat_topic_clustering seed-wildchat --limit 10000   # download one WildChat shard, ingest
uv run python -m agents wip.chat_topic_clustering worker                        # embed queued conversations (Ctrl-C when idle)
uv run python -m agents wip.chat_topic_clustering requeue                       # only if needed, see below
uv run python -m agents wip.chat_topic_clustering cluster                       # k-means + one label call per cluster
uv run python -m agents wip.chat_topic_clustering api                           # GET /topics, GET /search?q=..., POST /messages
```

Run `requeue` after a Ctrl-C mid-embed (that job is stuck in `running`) or a 429 storm (jobs out of attempts end `failed`):
it sets `running` and `failed` jobs back to `pending` with attempts reset, then start `worker` again.

Tests: `uv run pytest agents/wip/chat_topic_clustering` (they skip if Postgres is not running; live model tests: `-m e2e`).
Commands run from the repo root.

## Design

```
POST /messages | seed-wildchat -> ingest: append agents/wip/chat_topic_clustering/data/conversations/<sha256(id)>.jsonl, upsert conversation, coalesce job
jobs table (Postgres queue, SKIP LOCKED) -> worker: embed whole transcript (text-embedding-3-small) -> pgvector
cluster: k-means (k=40) over embeddings -> one LLM label call per cluster (topic, brands, sentiment)
GET /topics: clusters by size;  GET /search: embed query, cosine nearest conversations
No LLM call per message or conversation; only embeddings per conversation and labels per cluster.
```

## Data

The demo data is [WildChat-1M](https://huggingface.co/datasets/allenai/WildChat-1M) (Allen AI, ODC-BY licence,
not gated): about 838k real ChatGPT conversations in 14 parquet shards. `seed-wildchat` downloads only shard 0,
`train-00000-of-00014.parquet` (230 MB), into `data/raw/`, keeps conversations tagged English and not toxic,
and replays the first `--limit` of them through `ingest` in timestamp order. WildChat timestamps only assistant turns,
so a user turn takes the next assistant turn's time; conversations with no timestamp are skipped.

`data/` (the shard and the transcripts) is gitignored: re-run `seed-wildchat` to rebuild it.
LMSYS-Chat-1M was the alternative; it is gated and has no per-turn timestamps.

## Search eval

`evals/` measures whether search finds a conversation from a query someone might type: 100 cases in
`evals/cases.jsonl`, each a Codex-written query and the conversation it should find; pass = in the top 10.
The cases were hardened until about 80% pass, so the eval has room to show improvements, then a Codex judge
dropped the unfair ones (`evals.clean`). Results and the failure analysis: [evals/runs/README.md](evals/runs/README.md).

```sh
uv run --env-file <main checkout>/.env python -m agents.wip.chat_topic_clustering.evals.run                 # score the cases
uv run --env-file <main checkout>/.env python -m agents.wip.chat_topic_clustering.evals.cases new --n 100   # new cases (replaces them)
uv run --env-file <main checkout>/.env python -m agents.wip.chat_topic_clustering.evals.cases harden evals/runs/<run>.json --n 40
uv run --env-file <main checkout>/.env python -m agents.wip.chat_topic_clustering.evals.clean                # after every harden
```

## Results

Run on 2026-12-08 against WildChat shard 0, filtered to English and non-toxic, first 10k conversations:

- Seed: 54,415 messages / 9,984 conversations in ~34 s (16 skipped, no timestamp).
- Embed: 9,984 conversations, ~14.5M tokens (chars/4 estimate), ≈ $0.29 at $0.02/M.
  8 workers hit OpenAI's tokens-per-minute 429 on 457 jobs; requeued, 2 workers cleared them in 120 s.
- Cluster: k=40, 40 Codex label calls, 27 s. Largest: "JavaScript web application development" (574),
  "English grammar and parts of speech" (571), "Microbiology and laboratory methods" (536).
- Search: `q=running shoes and joggers` returns fitness gear and footwear conversations;
  `q=fix my python error` returns pip and import-error threads.

Known gaps: WildChat's language tag is per conversation, so some previews are non-English;
the preview is only the first user turn, so a "hey" opener can rank high on a match found later in the transcript;
a 429 counts as a normal failed attempt (no rate-limit-aware backoff).
