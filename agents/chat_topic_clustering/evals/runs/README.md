# Search eval runs

Each case is a query that should find one conversation. A case passes when that conversation is in the top 10
results of `nearest()`, the same SQL that `/search` runs. Each run records accuracy (pass rate, recall@1 and @5,
MRR), time (embed plus query, per case) and cost (query embeddings). Full per-case results stay in `runs/*.json`
(gitignored).

## 2026-12-08: baseline, then hardened to about 80%

**Final pass rate 0.82** on 100 cases, after four rounds that replaced the easiest queries with harder ones.

### Parameters

| | |
|---|---|
| Repo commit | `70dd50f`, plus this eval |
| Commands | `python -m agents.chat_topic_clustering.evals.cases new --n 100`, then `evals.run`; each round `evals.cases harden runs/<last>.json --n 40`, then `evals.run` |
| Index | 9,985 WildChat conversations, each embedded whole (first 24,000 chars) with `text-embedding-3-small`; pgvector cosine distance, exact scan (no index) |
| Cases | Conversations whose first message is unique and 30 to 2,000 characters long, sampled by `md5(id || 'search-eval-v1')`. Codex (`openai-codex:gpt-6.1-terra`) wrote one query per conversation from its first 4,000 characters. |
| Hardening | Each round takes the 40 easiest cases (rank 1, biggest distance lead over the runner-up) and has Codex rewrite the query: the person's goal in its own words, without the conversation's distinctive words, names and numbers. `level` in `cases.jsonl` counts the rewrites. |
| Versions | pydantic-ai 2.75.0, Python 3.13.12, Postgres 17 with pgvector |
| Machine | macOS (Darwin 25.5.0), local Postgres in Docker |

### Results

| Round | Cases rewritten | Pass (top 10) | Recall@1 | Recall@5 | MRR | p50 / p95 ms |
|---|---|---|---|---|---|---|
| 0 (first queries) | | 0.97 | 0.81 | 0.96 | 0.87 | 239 / 460 |
| 1 | 40 | 0.92 | 0.69 | 0.89 | 0.78 | 239 / 400 |
| 2 | 40 | 0.88 | 0.54 | 0.82 | 0.66 | 241 / 489 |
| 3 | 40 | 0.84 | 0.39 | 0.76 | 0.55 | 237 / 379 |
| 4 | 39 (every rank-1 case) | **0.82** | 0.29 | 0.72 | 0.47 | 237 / 392 |

Time is per case: one embedding call to OpenAI plus the SQL; the call dominates. Cost per run: about $0.00003 of
query embeddings (~1,300 tokens). Writing the queries ran on the Codex plan (about 260 calls over all rounds).

The final set: 19 cases at level 0, 38 at level 1, 19 at level 2, 13 at level 3, 11 at level 4.

### The 18 failures

| Cause | Count | What happened |
|---|---|---|
| Hub conversations | 5 | Long chats that open with "hi" or a jailbreak prompt cover many topics, so their one whole-transcript vector sits near everything and wins generic queries ("How current is the information this chatbot was trained on?" returned a "hi" chat). |
| Near-duplicate templates | 4 | Many users sent the same prompt template with small changes. "250 famous world landmarks coloring book" returned the "50 … Animals of the world" variant: the vector keeps the template and loses the number and subject. |
| Query hardened too far | 6 | The rewrite dropped what identifies the conversation ("Query database entities while retaining mandatory initialization arguments" for a C# constructor error). These are eval noise, not search misses. |
| Plain misses | 3 | Fair queries that ranked below 10, e.g. "futuristic galactic groovy dance music genres" (level 0). |

### What it says about search

- Paraphrase is not the weak spot: 28 of the first 40 rewrites still ranked first, and every level 3 and 4 case passes.
- Hubs are: one vector per whole conversation makes long multi-topic chats match everything. Embedding the
  first user turn (or each turn) separately, or skipping chats whose first message is a greeting, should fix most.
- Exact details (numbers, named subjects) get lost; a keyword match (Postgres full-text) next to the vector
  search would catch the template cases.

### What it says about the eval

- 6 of the 18 failures are queries that no search could fairly answer. A judge pass that rejects a rewrite unless
  the conversation is identifiable from it would make the 0.82 mean more.
- The near-duplicate filter only drops exact duplicates; dropping cases whose nearest neighbour is within a small
  cosine distance would remove the template ambiguity.
