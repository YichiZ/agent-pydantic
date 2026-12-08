# Chat topic clustering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ingest chat messages, embed conversations off a Postgres queue, cluster them, label clusters with Codex, and answer topic and semantic-search queries.

**Architecture:** One Python package. The ingest path only writes (transcript file + conversation row + job row). A worker embeds whole conversations; a cluster command runs k-means and makes one Codex call per cluster; a FastAPI app serves ingest and queries. Postgres (pgvector) holds jobs, vectors and clusters; `data/` holds transcripts.

**Tech Stack:** Python 3.13, uv, Postgres 17 + pgvector (Docker), psycopg 3, FastAPI, Pydantic AI, scikit-learn, pyarrow, pytest.

**Spec:** `docs/2026-12-07-chat-topic-clustering-design.md`

## Global Constraints

- Embeddings: `openai:text-embedding-3-small` (1536-d) via `pydantic_ai.Embedder`; key from `.env` `OPENAI_API_KEY`.
- Labels: `openai-codex:gpt-6.1-terra` via `pydantic_ai.Agent` on the Codex CLI login. Never in unit tests.
- No LLM call per message or per conversation. LLM calls happen only in `cluster`.
- Unit tests never call a model: embed/label functions are injected and stubbed. Live tests are `@pytest.mark.e2e`, off by default.
- Tests run against a real Postgres (`DATABASE_URL_TEST`, database `chat_topic_clustering_test`), schema reset per test.
- Transcripts live in `data/conversations/<conversation_id>.jsonl`; `data/` is gitignored.
- Constants in `chat_topic_clustering/config.py`: `EMBED_MODEL`, `LABEL_MODEL`, `CLUSTER_K = 40`, `MAX_ATTEMPTS = 5`, `EMBED_MAX_CHARS = 24_000`, `DATA_DIR`.

## Review Focus

1. Two messages for one conversation arrive while a worker is embedding it → the second must still get embedded (version check in `complete`). Test in Task 3.
2. A conversation longer than the embedding model's limit → text truncated to `EMBED_MAX_CHARS`, no API error. Test in Task 3.
3. Fewer conversations than `CLUSTER_K` → clustering uses `k = min(CLUSTER_K, n)`; zero embedded conversations → no-op. Test in Task 5.
4. A job that keeps failing → retried with backoff, `failed` after `MAX_ATTEMPTS`, never claimed again. Test in Task 3.
5. Bad ingest input (empty text, role not user/assistant, missing conversation_id) → 422, nothing written. Test in Task 6.

---

### Task 1: Scaffold, Postgres, schema

**Files:**
- Create: `pyproject.toml`, `docker-compose.yml`, `chat_topic_clustering/__init__.py`, `chat_topic_clustering/config.py`, `chat_topic_clustering/schema.sql`, `chat_topic_clustering/db.py`, `tests/conftest.py`, `tests/test_db.py`

**Interfaces:**
- Produces: `db.connect(url: str | None = None) -> psycopg.Connection` (autocommit, `register_vector`), `db.reset_schema(conn) -> None`; pytest fixture `conn` (fresh schema) and `data_dir` (tmp path, patched into `config.DATA_DIR`).

Schema (`schema.sql`):
```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE conversations (id text PRIMARY KEY, user_id text, preview text, message_count int NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  embedding vector(1536), cluster_id int);
CREATE TABLE jobs (conversation_id text PRIMARY KEY REFERENCES conversations(id), status text NOT NULL,
  version int NOT NULL DEFAULT 1, attempts int NOT NULL DEFAULT 0, run_at timestamptz NOT NULL DEFAULT now(), last_error text);
CREATE INDEX jobs_ready ON jobs (run_at) WHERE status = 'pending';
CREATE TABLE clusters (id int PRIMARY KEY, topic text NOT NULL, brands text[] NOT NULL, sentiment text NOT NULL,
  size int NOT NULL, centroid vector(1536), labeled_at timestamptz NOT NULL DEFAULT now());
```

- [ ] Step 1: `docker-compose.yml` with `pgvector/pgvector:pg17` on port 5433, db `chat_topic_clustering`, plus `chat_topic_clustering_test` created by an init script. `docker compose up -d`.
- [ ] Step 2: Write `test_schema_has_tables`: after `reset_schema`, `conversations`, `jobs`, `clusters` exist and `vector` extension is installed.
- [ ] Step 3: Run `uv run pytest tests/test_db.py -v` → FAIL (no module).
- [ ] Step 4: Implement `db.py` (`reset_schema` drops the three tables then runs `schema.sql`) and the fixtures.
- [ ] Step 5: Run → PASS. Commit `chore: scaffold, postgres, schema`.

### Task 2: Ingest

**Files:** Create `chat_topic_clustering/ingest.py`, `tests/test_ingest.py`

**Interfaces:**
- Produces: `class Message(BaseModel)`: `conversation_id: str (min_length=1)`, `user_id: str`, `role: Literal['user','assistant']`, `text: str (min_length=1)`, `ts: datetime | None = None`.
  `ingest(conn, msg: Message) -> None`; `read_transcript(conversation_id: str) -> list[dict]`.

`ingest` appends one JSON line to the transcript file, then upserts `conversations` (`preview` = first user text, `message_count + 1`, `updated_at = now()`), then upserts `jobs`: insert `status='pending'`, on conflict set `status='pending', version = jobs.version + 1, attempts = 0, run_at = now()`.

- [ ] Step 1: Tests:
  - `test_ingest_appends_transcript`: two messages → `read_transcript` returns both in order.
  - `test_ingest_coalesces_jobs`: three messages, one conversation → exactly one job row, `version == 3`, `status == 'pending'`.
  - `test_preview_is_first_user_message`: assistant message then user "nike shoes" → preview `"nike shoes"`.
- [ ] Step 2: Run → FAIL. Step 3: implement. Step 4: run → PASS. Step 5: commit `feat: ingest writes transcript, row, job`.

### Task 3: Queue and embed worker

**Files:** Create `chat_topic_clustering/queue.py`, `chat_topic_clustering/worker.py`, `tests/test_worker.py`

**Interfaces:**
- Consumes: `ingest`, `read_transcript` (Task 2).
- Produces: `claim(conn) -> Job | None` (`Job(conversation_id: str, version: int, attempts: int)`), `complete(conn, job) -> None`, `fail(conn, job, error: str) -> None`;
  `EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]`; `async run_once(conn, embed: EmbedFn) -> bool` (False when nothing claimed); `transcript_text(rows) -> str`.

`claim`: `UPDATE jobs SET status='running', attempts = attempts + 1 WHERE conversation_id = (SELECT conversation_id FROM jobs WHERE status='pending' AND run_at <= now() ORDER BY run_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING ...`.
`complete`: `status='done'` only `WHERE version = job.version` (a newer message leaves it pending).
`fail`: same version guard; `status = 'failed'` if `attempts >= MAX_ATTEMPTS`, else `'pending'` with `run_at = now() + 2^attempts seconds`, store `last_error`.
`transcript_text`: lines `"{role}: {text}"` joined by newline, cut to `EMBED_MAX_CHARS`.
`run_once`: claim → read transcript → embed one text → `UPDATE conversations SET embedding` → complete; any exception → fail.
`# ponytail: a worker that dies mid-job leaves it 'running' forever; add a visibility timeout if that matters.`

- [ ] Step 1: Tests (stub embed returns `[[0.1]*1536]`):
  - `test_run_once_embeds_and_completes`: after ingest + `run_once` → embedding set, job `done`.
  - `test_message_during_embed_keeps_job_pending`: claim, ingest another message, complete → job `pending`, `version == 2`.
  - `test_failure_backs_off_then_fails`: embed raises → after 1 run status `pending`, `run_at > now()`; set `attempts = MAX_ATTEMPTS - 1` and `run_at = now()`, run again → `failed`, `claim` returns None.
  - `test_long_transcript_truncated`: 30k-char message → stub receives a text of length `EMBED_MAX_CHARS`.
  - `test_run_once_empty_queue_returns_false`.
- [ ] Step 2: Run → FAIL. Step 3: implement. Step 4: run → PASS. Step 5: commit `feat: postgres job queue and embed worker`.

### Task 4: Model adapters

**Files:** Create `chat_topic_clustering/models.py`, `tests/test_models_e2e.py`

**Interfaces:**
- Produces: `async embed_texts(texts: list[str]) -> list[list[float]]` (uses `Embedder(EMBED_MODEL).embed_documents`);
  `class ClusterLabel(BaseModel)`: `topic: str`, `brands: list[str]`, `sentiment: Literal['positive','neutral','negative','mixed']`;
  `async label_cluster(samples: list[str]) -> ClusterLabel` (`Agent(LABEL_MODEL, output_type=ClusterLabel)`, instructions: name the shared topic in ≤5 words, list brands mentioned, overall user sentiment).

- [ ] Step 1: `@pytest.mark.e2e` tests: `embed_texts(['nike running shoes'])` returns one 1536-length vector; `label_cluster` on three shoe snippets returns a topic and `'Nike'` in brands.
- [ ] Step 2: Implement. Step 3: `uv run pytest -m e2e tests/test_models_e2e.py -v` → PASS (needs key + Codex login). Commit `feat: openai embeddings and codex cluster labels`.

### Task 5: Clustering

**Files:** Create `chat_topic_clustering/cluster.py`, `tests/test_cluster.py`

**Interfaces:**
- Consumes: `LabelFn = Callable[[list[str]], Awaitable[ClusterLabel]]`, `ClusterLabel` (Task 4).
- Produces: `async run_clustering(conn, label: LabelFn, k: int = CLUSTER_K, samples_per_cluster: int = 5) -> int` (number of clusters written).

Load all embedded conversations; `k = min(k, n)`; `KMeans(n_clusters=k, n_init='auto', random_state=0)`; replace `clusters` rows and set `conversations.cluster_id` in one transaction; samples = previews of the conversations nearest each centroid. One `label` call per cluster.
`# ponytail: full re-cluster each run, fine to ~100k conversations; upgrade: assign new ones to nearest centroid.`

- [ ] Step 1: Tests (stub label counts calls):
  - `test_clusters_two_obvious_groups`: 6 conversations, 3 near vector A, 3 near vector B, `k=2` → 2 clusters, sizes `[3, 3]`, each group shares a `cluster_id`, label called twice.
  - `test_k_capped_by_conversation_count`: 3 conversations, `k=40` → returns 3.
  - `test_no_embeddings_is_noop`: returns 0, label never called.
- [ ] Step 2: Run → FAIL. Step 3: implement. Step 4: run → PASS. Step 5: commit `feat: k-means clustering with one label call per cluster`.

### Task 6: API

**Files:** Create `chat_topic_clustering/api.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: `ingest`, `Message`, `EmbedFn`.
- Produces: `create_app(conn_factory, embed: EmbedFn) -> FastAPI` with
  `POST /messages` (body `Message`) → 202 `{"status": "queued"}`;
  `GET /topics` → `[{cluster_id, topic, brands, sentiment, size}]` ordered by size desc;
  `GET /search?q=&limit=20` → `[{conversation_id, topic, preview, distance}]` ordered by `embedding <=> q`.

- [ ] Step 1: Tests with `TestClient`:
  - `test_post_message_queues`: 202, job row exists.
  - `test_bad_messages_rejected`: empty text, `role='system'`, missing `conversation_id` → 422 each, no files, no rows.
  - `test_topics_sorted_by_size`: insert two clusters → larger first.
  - `test_search_returns_nearest`: conversations embedded at A and B, stub embeds query to A → first result is the A conversation.
- [ ] Step 2: Run → FAIL. Step 3: implement. Step 4: run → PASS. Step 5: commit `feat: ingest and query api`.

### Task 7: WildChat seed and CLI

**Files:** Create `chat_topic_clustering/seed_wildchat.py`, `chat_topic_clustering/__main__.py`, `tests/test_seed.py`, `README.md`

**Interfaces:**
- Consumes: `ingest`, `Message`, `run_once`, `run_clustering`, `embed_texts`, `label_cluster`, `create_app`.
- Produces: `wildchat_messages(table: pyarrow.Table, limit: int) -> list[Message]` (English, `toxic == False`, first `limit` conversations; one `Message` per turn, `conversation_id = conversation_hash`, `user_id = hashed_ip`, sorted by turn timestamp, falling back to row `timestamp`);
  CLI: `python -m chat_topic_clustering {api,worker,cluster,seed-wildchat}`.

`seed-wildchat` downloads `data/train-00000-of-00014.parquet` from `https://huggingface.co/datasets/allenai/WildChat-1M/resolve/main/` into `data/raw/` once, then ingests `--limit 10000` conversations. `worker` loops `run_once`, sleeping 1 s when idle. Check the real turn schema against one row before writing `wildchat_messages`.

- [ ] Step 1: Test `test_wildchat_filters_and_orders`: a 3-row in-memory `pyarrow.Table` (one non-English, one toxic, one valid with 2 turns given out of time order) → 2 messages, same conversation, time order.
- [ ] Step 2: Run → FAIL. Step 3: implement. Step 4: run → PASS.
- [ ] Step 5: README: setup (`docker compose up -d`, `.env`), the four commands in order, the design picture in 6 lines. Commit `feat: wildchat seed and cli`.

### Task 8: End-to-end run

- [ ] Step 1: `seed-wildchat --limit 10000`, run `worker` until the queue is empty (`SELECT status, count(*) FROM jobs GROUP BY 1` shows only `done`).
- [ ] Step 2: `cluster` → 40 clusters labelled; spot-check 5 labels in `GET /topics` against their sample previews.
- [ ] Step 3: `GET /search?q=joggers` returns footwear conversations if WildChat has any; otherwise pick a query matching a real cluster. Record the counts, embedding cost and timings in README. Commit `docs: end-to-end results`.
