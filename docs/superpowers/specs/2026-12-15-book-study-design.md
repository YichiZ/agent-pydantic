# Book study bot: design

## Intent

The user is studying *AI Engineering* (Chip Huyen, O'Reilly) from their own PDF copy and wants a study partner for
the book:

- **Ask** questions about it and get answers grounded in the book, with citations to go back and reread.
- **Quiz** them on a chapter or topic, grade their free-text answers against the book.
- **Remember weak spots** across sessions, so "quiz me" drifts toward sections they keep missing or haven't seen.

Success: a study session where the bot sends them back to the right section of the book, and a week later the quiz
targets what they got wrong last time.

## Goals, non-goals, anti-goals

Goals
- Ingest the PDF once into chunks + embeddings in a vector database.
- Terminal chat with two modes (ask, quiz) the user can switch between freely in one session.
- Every answer and every grade cites chapter › section and PDF page.
- Persistent per-section mastery that steers quiz selection.

Non-goals
- Multiple books, uploads, a web UI, multi-user. (One book, one user, one terminal.)
- Reading figures/images or tables beyond what the PDF's text layer gives.
- Spaced-repetition scheduling with due dates (weak-spot weighting is enough for now).

Anti-goals (a failure even if it runs)
- Answers that blend general knowledge into "the book says". The bot must say plainly when the book doesn't cover
  something before adding anything outside it, and label the outside part.
- Trivia quizzes ("what year…"). Questions test understanding: explain, compare, why, when would you.
- Committing any of the book's text, chunks, or the database to git. It's a copyrighted book; everything derived
  from it stays local and gitignored.

## Constraints

- Lives in this repo as a new package `agents/book_study/`, run as `uv run python -m agents book_study <cmd>` (the
  dispatcher in `agents/__main__.py` finds `cli.py`'s `main(argv) -> int`).
- Python 3.13, Pydantic AI. Use Pydantic AI's own pieces wherever they fit (`Agent`, tools, `Embedder`,
  structured `output_type`, message history) rather than hand-rolled equivalents.
- LLM: the Codex subscription via Pydantic AI, `openai-codex:gpt-6.1-terra` (same as `agents/revenue` and
  `chat_topic_clustering`). No per-token LLM spend.
- Embeddings: OpenAI `text-embedding-3-small` via `pydantic_ai.Embedder` (user picked OpenAI embeddings; ~1¢ to
  embed the book once). Every search also embeds the query with the same model, a recurring but negligible cost
  (~$0.02 per million tokens; a whole semester of questions stays well under a cent). Needs `OPENAI_API_KEY` in the
  main checkout's `.env`.
- PDF: `/Users/yichizhang/Desktop/AI Engineering by Chip Huyen.pdf` (991 pages, Calibre export, clean text layer).
  Path passed on the command line, not hard-coded.
- Follow `chat_topic_clustering`'s patterns: `config.py` constants, `db.py` with `register_vector`, `schema.sql`,
  its own `docker-compose.yml` with `pgvector/pgvector:pg17`, lazy `@cache` model builders so imports never touch
  the network.

## Approaches considered

- **A. Postgres + pgvector, hybrid search (picked).** Chunks and embeddings in pgvector, quiz history in the same
  database, Docker like `chat_topic_clustering`. Hybrid retrieval (vector + Postgres full-text) because the book is
  full of exact terms (RLHF, LoRA, KV cache) that pure embeddings blur. Cost: Docker must be running to study.
- B. One SQLite file + numpy brute-force cosine. ~1,500 chunks searches in milliseconds, no server. Rejected: the
  user asked for a vector database, and pgvector is itself a topic of the book.
- C. Chroma / LanceDB. A new dependency that buys nothing over A. Dropped.

User picked A, with OpenAI embeddings and Codex for everything else.

## How it works

### Ingest (`ingest` command, run once; re-running replaces chunks, never quiz history)

1. Read the PDF with `pypdf` (new dependency; small, pure Python). Its outline gives 178 bookmarks
   (chapter › section › subsection) with page numbers, verified on this file.
2. Split the text at the bookmarks themselves, not at page boundaries: for each bookmark, find its heading line on
   its start page and cut there, so a subsection that starts mid-page (or several on one page) gets exactly its own
   text, and a parent's intro text before its first child belongs to the parent. If a heading can't be found on its
   page, fall back to the page start and log it. Each resulting piece is a **node** keyed by its stable section path
   (`"6. RAG and Agents › RAG › Retrieval Algorithms"`); nodes are what chunks cite.
   - **Section** (the unit for mastery, quiz picks and `progress`) is the level-2 entry, chapter › section (e.g.
     `"6. RAG and Agents › RAG"`). Subsections roll up into it. Chapter-level intro text rolls up to a synthetic
     `"<chapter> › Introduction"` section.
3. Split each section into **chunks** of ~500 tokens (tiktoken `cl100k_base`) with ~50 tokens overlap, breaking on
   paragraph boundaries where possible. Each chunk records: chapter title, section path
   (`"6. RAG and Agents › RAG › Retrieval Algorithms"`), start/end PDF page, text.
4. Embed chunks in batches with `Embedder.embed_documents`; store in `chunks` with a `vector(1536)` column and a
   generated `tsvector` column.
5. Skip front/back matter that isn't study material (copyright, index, "About the Author", O'Reilly
   ads). Builder decides the exact list from the outline; Preface stays.

### Retrieval

`search(query, k=6, chapter=None)`: embed the query (`embed_query`), take top-N by cosine and top-N by `ts_rank`,
merge with reciprocal rank fusion, return k chunks with their section path and pages. Optional chapter filter for
quiz mode. No reranker for now.

### Chat (`chat` command)

One Pydantic AI `Agent` in a terminal REPL, message history kept for the session. Tools:

- `search_book(query, chapter?)`: the retrieval above.
- `start_quiz(scope?)`: pick a section (see Mastery) and return its chunks, so the agent writes one question.
- `record_grade(section_path, question, user_answer, score, feedback)`: persist a quiz result.

Instructions tell it: answer from retrieved passages, cite `[section path, p. N]` for every claim from the book, say
"the book doesn't cover this" before any outside knowledge and label that part; in quiz mode ask one
understanding-level question at a time, wait for the answer, grade 0–2 (missed / partial / got it) against the
passages, say what was right and what was missed with a citation, then call `record_grade`. The user can ask
follow-ups mid-quiz and say "next" or "back to questions" freely; the agent tracks mode from the conversation.

Grading uses the same agent (structured `output_type` is not needed for the conversational reply; `record_grade`'s
typed arguments are the structured part).

### Mastery (weak spots)

Table `attempts(section_path, asked_at, question, user_answer, score, feedback)`, keyed on the stable section path
string, not a row id, so re-ingesting (to retune chunking or the skip list) keeps all history. Re-ingest deletes and
rewrites `chunks` only. Attempts whose section path no longer exists after a re-ingest are kept but hidden from
`progress` and quiz selection. A section's mastery is its recent
average score (last 3 attempts). `start_quiz` picks within the requested scope (a chapter, a topic matched via
search, or the whole book): unseen sections and sections with mastery below "got it" are weighted up; mastered
sections still appear occasionally. A `progress` command prints mastery per chapter/section so the user can see their
weak spots.

### Commands

```
uv run python -m agents book_study init-db
uv run --env-file <main>/.env python -m agents book_study ingest "<path to pdf>"
uv run --env-file <main>/.env python -m agents book_study chat
uv run python -m agents book_study progress
```

### Local-only data

The database volume holds all book text. Nothing derived from the book is written into the repo tree; if the builder
needs a cache file (e.g. extracted text), it goes in `agents/book_study/data/`, gitignored.

## Testing

- Offline unit tests: outline → section assignment, chunking (sizes, overlap, boundaries), RRF merge, quiz section
  selection weighting. Use a tiny synthetic PDF or fake outline, never the book's text in fixtures.
- `services` tests against the Docker Postgres (skip if down): insert + hybrid search, attempts + mastery.
- `e2e` (opt-in): ingest a few pages, ask one question, check a citation is present.

## Left to the builder

- Exact chunk size/overlap tuning, RRF constant, N per leg, the front/back-matter skip list.
- Port number for the new Postgres container (avoid 5432/5433, already used).
- REPL niceties (history, colors). Keep it plain.
- Whether `progress` also shows recent misses with their feedback.
