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
| Commands | `python -m agents.wip.chat_topic_clustering.evals.cases new --n 100`, then `evals.run`; each round `evals.cases harden runs/<last>.json --n 40`, then `evals.run` |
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
- Hubs looked like the weak spot: one vector per whole conversation makes long multi-topic chats match
  generic queries. Tested below: they were only the top hit for 4 of 100 queries, and embedding the first
  message instead made search worse.
- Exact details (numbers, named subjects) get lost. Tested below: Postgres full-text search next to the vector
  search did not catch the template cases and made ranking worse.

### What it says about the eval

- These two notes were wrong; see "Cleaning the unfair cases" below. A judge that reads the whole conversation
  found 1 unfair query among the 18 failures, not 6 (the 6 were judged from first messages only). The
  "template" failures name the details that set them apart, so they are search misses, not ambiguous cases.

## 2026-12-08: first-message embedding experiment

**Embedding only the first user message is worse (pass 0.62 vs 0.82). Searching both vectors and keeping the
closer one ranks targets higher (recall@1 0.29 to 0.38, MRR 0.475 to 0.528) but finds no more of them in the
top 10 (0.80 vs 0.82).**

### Parameters

| | |
|---|---|
| Repo commit | `04ab367`, plus `evals/first_message.py` and `evals.run --index` |
| Commands | `python -m agents.wip.chat_topic_clustering.evals.first_message`, then `evals.run --index {transcript,first,both}` with `--cases cases.jsonl` and `--cases cases-round0.jsonl` |
| first_embedding | New column `conversations.first_embedding`: `text-embedding-3-small` of `user: <first user message>`, same 24,000-char and 8,000-token caps as the transcript. Backfill: 9,985 messages, 3,116,946 tokens, $0.06, 2 min 24 s. |
| Indexes | `transcript`: `embedding`, what `/search` uses. `first`: `first_embedding`. `both`: `LEAST` of the two cosine distances. All exact scans. |
| Case sets | `cases.jsonl`, the hardened 100 above. `cases-round0.jsonl`, the same 100 conversations with their first, unhardened queries. |

### Results

| Cases | Index | Pass (top 10) | Recall@1 | Recall@5 | MRR | p50 / p95 ms |
|---|---|---|---|---|---|---|
| hardened | transcript | **0.82** | 0.29 | 0.72 | 0.475 | 234 / 338 |
| hardened | first | 0.62 | 0.33 | 0.56 | 0.432 | 221 / 348 |
| hardened | both | 0.80 | **0.38** | 0.72 | **0.528** | 278 / 406 |
| round 0 | transcript | **0.97** | 0.81 | 0.96 | 0.872 | 259 / 674 |
| round 0 | first | 0.88 | 0.74 | 0.86 | 0.791 | 246 / 530 |
| round 0 | both | **0.97** | **0.85** | 0.96 | **0.898** | 288 / 422 |

Cost per run: about $0.00003 of query embeddings, as before.

### What changed, case by case (hardened set)

- `first` lost 25 cases the transcript found. None of those conversations opens with a tiny message (median
  first message: 76 characters). The queries describe what the conversation became, which the first message
  alone does not hold. The queries were written from the first 4,000 characters of each transcript, so this set
  leans toward whole-conversation content; people looking for an old chat probably remember it the same way.
- A short-opener chat ("hi" and the like) was the top hit for 4 queries with `transcript`, 2 with `first` and 3
  with `both`. Hubs are a minor effect.
- `both` fixed 3 misses (including "250 famous world landmarks coloring book") and pushed 5 cases that sat at
  ranks 2 to 9 out of the top 10: short first-message vectors of other conversations sit close to short queries.
  ±2 cases in 100 is within noise; the gain at rank 1 (+9 hardened, +4 round 0) points the same way on both sets.
- Bias to keep in mind: the hardened set was built by rewriting the cases `transcript` found easily, so it is
  harder for `transcript` by construction. `both` still wins on recall@1 on the unhardened round-0 set.

### Verdict

`both` is a modest win for what a user sees first (the top result) and a wash for whether the conversation is
found at all. It costs a second vector per conversation (+24% embedding tokens at ingest) and 30 to 45 ms more
per search on an exact scan. Not wired into the worker or `/search`; `first_embedding` stays an experiment column.

## 2026-12-08: keyword and hybrid search experiment

**Keyword search alone is far weaker than vector search, and fusing the two finds no more targets while ranking
them worse (recall@1 0.81 to 0.70 on the original queries). Keyword search rescued 1 of vector search's misses.**

### Parameters

| | |
|---|---|
| Repo commit | the first-message commit, plus `evals/fts.py` and `evals.run --index keyword/hybrid` |
| Commands | `python -m agents.wip.chat_topic_clustering.evals.fts`, then `evals.run --index {keyword,hybrid}` on both case sets |
| fts | New column `conversations.fts`: `to_tsvector('english', …)` of the same transcript text the embedding sees, GIN index. Backfill: 9,985 conversations in 17 s, no API cost. |
| keyword | Any of the query's stemmed words (`plainto_tsquery` with `&` turned into `|`), ranked by `ts_rank_cd(fts, q, 2)`. Normalization 2 divides by document length; without it long transcripts win every query (round 0 pass 0.41, normalization 1: 0.49, 8: 0.67, 2: 0.81). |
| hybrid | Reciprocal rank fusion: top 50 by vector distance and top 50 by keyword rank, score = sum of 1 / (60 + rank). |

### Results

| Cases | Index | Pass (top 10) | Recall@1 | Recall@5 | MRR | p50 / p95 ms |
|---|---|---|---|---|---|---|
| hardened | transcript (vector, current) | **0.82** | **0.29** | **0.72** | **0.475** | 234 / 338 |
| hardened | keyword | 0.15 | 0.01 | 0.10 | 0.040 | 42 / 92 |
| hardened | hybrid | 0.67 | 0.18 | 0.50 | 0.307 | 273 / 414 |
| round 0 | transcript (vector, current) | **0.97** | **0.81** | **0.96** | **0.872** | 259 / 674 |
| round 0 | keyword | 0.81 | 0.39 | 0.70 | 0.507 | **33 / 67** |
| round 0 | hybrid | **0.97** | 0.70 | 0.92 | 0.795 | 284 / 445 |

Keyword runs make no API call, so they cost nothing and take ~35 ms; vector and hybrid pay one query embedding.

### What happened

- The hardened set is built against keyword search: hardening asked for queries without the conversation's
  distinctive words, names and numbers, which is exactly what keyword search matches. Judge keyword search on
  the round-0 set; there it finds 81 of 100, against 97 for vector search.
- Of vector search's misses (18 hardened, 3 round 0), keyword search found 1 in each set ("futuristic galactic
  groovy dance music genres", at rank 1). It did not find "250 famous world landmarks coloring book": the
  template words shared by all the coloring-book prompts outweigh "250" and "landmarks".
- `ts_rank_cd` has no term rarity weighting (no IDF): "landmarks" counts the same as "write". A real BM25 ranking
  (an extension such as ParadeDB's `pg_search`) may do better; not tested.
- Equal-weight fusion lets the weaker keyword list pull targets down from rank 1: 14 lost and 3 gained on round 0,
  17 lost and 6 gained on the hardened set.

### Verdict

Keep vector-only search. Keyword search would only be worth another try with BM25 ranking, and then fused with a
lower weight than the vector list. `fts` stays an experiment column, like `first_embedding`.

## 2026-12-08: cleaning the unfair cases

**A Codex judge dropped 9 of the 100 cases as unfair; only 1 of them was a search miss. On the 91 left, vector
search passes 0.81 (was 0.82 on 100), so the set stays at about 80% with no new hardening.**

### Parameters

| | |
|---|---|
| Command | `python -m agents.wip.chat_topic_clustering.evals.clean`, then `evals.run` |
| Judge | `openai-codex:gpt-6.1-terra`, one call per case, instructions in `evals/clean.py`. It sees the query and the target conversation's first 4,000 characters, never the search results, so it cannot excuse a miss. Fair = a person who remembers the conversation could type the query, and the query names something specific to it. |
| Output | Fair cases stay in `cases.jsonl` (91). Dropped cases, with the judge's reason, go to `cases-dropped.jsonl` (9). |

### Results

| Cases | Pass (top 10) | Recall@1 | Recall@5 | MRR | p50 / p95 ms |
|---|---|---|---|---|---|
| 100, before cleaning | 0.82 | 0.29 | 0.72 | 0.475 | 234 / 338 |
| **91, after cleaning** | **0.81** | 0.29 | 0.74 | 0.473 | 249 / 331 |

### What the judge dropped

- 9 queries that name only a generic task once hardening took the specifics out ("Comprehensive guide to
  recovering emotional wellbeing through treatment and everyday habits" for a conversation about depression).
  Levels: 3 at level 1, 4 at level 2, 1 each at 3 and 4.
- Search had found 8 of the 9 anyway: with no detail in the query to contradict, the right conversation can still
  be the nearest. Unfair for a person is not the same as hard for search.
- The one dropped miss: "Query database entities while retaining mandatory initialization arguments" for a C#
  SQLite constructor error; the judge noted the conversation never asks to keep the arguments.

### Where the judge and the earlier read disagree

The earlier analysis called 6 failures unfair from each conversation's first message. The judge, reading the
conversation, kept 5. Spot-checked two: the "academic tossups" query is a set of pasted quiz-bowl questions
(tossups, though the word never appears); the "teacher siding with a revolutionary student against religious
authority" query describes the Fire Emblem Three Houses Black Eagles plot without naming it. Both are fair,
if hard. The 17 failures left are search misses.

### A near-duplicate filter was considered and dropped

The idea was to drop cases whose conversation has a near-twin (cosine distance below a threshold). Nearest
neighbour distances run from 0.03 to a median of 0.31, and most cases with a close neighbour pass, because their
query names the detail that differs. The two failures that looked like template ambiguity name exactly that
detail ("250 famous world landmarks" vs a "50 … Animals of the world" twin). A threshold would have dropped
fair cases, so there is none.

### Workflow from here

`cases new` → `evals.run` → `cases harden … --n 40` → **`evals.clean`** → `evals.run`. Every hardening round
is followed by a clean, so each new rewrite is checked before it counts.
