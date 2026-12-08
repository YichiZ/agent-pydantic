# Chat topic clustering — design

## Why
Build a small, working chat-analytics pipeline: ingest a stream of chat messages, group conversations by
topic with embeddings, and answer analytics questions over them. The design choices: conversation as the unit,
async queue, embed on ingest, cluster, LLM labels clusters (not messages).

## Goals / non-goals
- Goal: runs end to end on a laptop; small enough to explain in 5 minutes.
- Non-goals: Kafka, ClickHouse, S3, auth, a UI, real scale.
- Anti-goal: an LLM call per message or per conversation.

## Stack (decided by Yichi)
- Postgres (Docker) + pgvector: metadata, job queue, vectors.
- Plain files in `data/` as the S3 stand-in for transcripts.
- Pydantic AI for model calls: `openai:text-embedding-3-small` (OPENAI_API_KEY) for embeddings,
  `openai-codex:` (Codex CLI login) for cluster labels.

## Flow
1. `POST /messages {conversation_id, user_id, role, text}` → append to `data/conversations/<id>.jsonl`,
   upsert `conversations` row, insert a `jobs` row. Nothing else on the request path.
2. Worker claims jobs with `FOR UPDATE SKIP LOCKED`; retries with backoff, `failed` after N tries.
   Re-reads the whole transcript file and embeds it (1536-d) onto the conversation row. Many queued jobs for
   one conversation collapse into one embed.
3. `cluster` command (run on a timer): k-means over conversation vectors; for each cluster, one Codex call
   with a few sample conversations → `ClusterLabel {topic, brands[], sentiment}`; conversations get a cluster_id.
4. Query: `GET /topics` (cluster label, count, sentiment); `GET /search?q=` (embed query, nearest
   conversations by cosine — "joggers" finds "trainers").
5. Dataset (Yichi picked WildChat only, no synthetic chats):
   - WildChat-1M (allenai, ODC-BY, not gated): download one Parquet shard (~240 MB) to `data/raw/`, keep ~10k
     English, non-toxic conversations. Replay each turn as a message event in timestamp order.

## Approaches considered
- **Embed + cluster + label clusters (picked):** few LLM calls; cross-conversation patterns via vector space.
- Codex labels every conversation: simpler, but cost grows with traffic.
- Online/incremental clustering per message: more real-time, much more code for a demo.

## Known ceilings
- k-means re-runs from scratch: fine to ~100k conversations; upgrade = assign new ones to nearest centroid.
- Re-embedding the whole conversation on each new message: long chats cost more; upgrade = rolling summary.

## Builder's calls
FastAPI for the two endpoints, scikit-learn KMeans (k picked by a constant), one `pyproject` via uv,
tests for queue claim/retry and the ingest path; model calls stubbed in tests.
