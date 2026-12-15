# Book Study Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A terminal study partner for the user's *AI Engineering* PDF: grounded Q&A with citations, quizzes graded
against the book, and per-section weak-spot memory.

**Architecture:** `pypdf` reads text + the bookmark outline; text is cut at headings into nodes, chunked, embedded
with OpenAI, stored in Postgres/pgvector with a `tsvector` column. Hybrid search (cosine + full-text, merged with
RRF) feeds one Pydantic AI agent on the Codex subscription that has `search_book`, `start_quiz` and `record_grade`
tools. Quiz attempts are keyed on the stable section path.

**Tech Stack:** Python 3.13, Pydantic AI (`Agent`, `Embedder`), psycopg 3 + pgvector, tiktoken, pypdf, pytest.

**Spec:** `docs/superpowers/specs/2026-12-15-book-study-design.md`

## Global Constraints

- Package `agents/book_study/`; entry `cli.py` with `main(argv: list[str]) -> int`, run as `uv run python -m agents book_study <cmd>`.
- LLM: `openai-codex:gpt-6.1-terra`. Embeddings: `openai:text-embedding-3-small`, `vector(1536)`.
- Model objects are built lazily behind `@cache` (importing a module never touches network or credentials).
- Nothing derived from the book in git: no book text in tests or fixtures; `agents/book_study/data/` gitignored.
- Postgres: `pgvector/pgvector:pg17`, host port `5434`, databases `book_study` and `book_study_test`, user/password `postgres`.
- Tests offline by default; DB tests skip when Postgres is down; live tests marked `e2e`.
- Follow `agents/chat_topic_clustering/` patterns (`config.py`, `db.py`, `schema.sql`, `tests/conftest.py`).
- Every answer/grade cites `[section path, p. N]`; the agent says "the book doesn't cover this" before any outside knowledge.

## Review Focus

1. **Chat before ingest** (empty `chunks`): `chat` should print "No book ingested yet: run `ingest <pdf>` first." and exit 1, not open a REPL that answers from nothing. → Task 7 test `test_chat_refuses_empty_db`.
2. **Heading not found on its start page** (text layer differs from bookmark title: curly quotes, line-wrapped title): fall back to the page start and log a warning, never drop the node. → Task 2 test `test_heading_missing_falls_back_to_page_start`.
3. **Quiz scope matching nothing** ("quiz me on chapter 14"): `pick_section` returns `None` and the tool tells the agent the scope matched no section so it can say so. → Task 6 test `test_pick_section_unknown_scope_returns_none`.
4. **Re-ingest keeps history**: attempts survive `ingest` re-run; attempts on paths that vanished are hidden from `progress`/selection. → Task 4 test `test_reingest_keeps_attempts` and Task 6 test `test_orphan_attempts_hidden`.
5. **Missing credentials** (no `OPENAI_API_KEY`, stale Codex login): CLI prints one line naming what's missing and how to fix it, exit 1, no traceback. → Task 7 test `test_missing_openai_key_message`.

---

### Task 1: Package scaffold and database

**Files:**
- Create: `agents/book_study/__init__.py`, `config.py`, `db.py`, `schema.sql`, `docker-compose.yml`, `docker/init-test-db.sql`
- Create: `agents/book_study/tests/__init__.py`, `tests/conftest.py`, `tests/test_db.py`
- Modify: `pyproject.toml` (add `pypdf`), `.gitignore` (add `agents/book_study/data/`)

**Interfaces:**
- Produces: `config.DATABASE_URL` (default `postgresql://postgres:postgres@localhost:5434/book_study`), `config.EMBED_MODEL`, `config.CHAT_MODEL`, `config.EMBED_DIM = 1536`;
  `db.connect(url: str | None = None) -> psycopg.Connection`, `db.init_db(conn) -> None`, `db.reset_schema(conn) -> None` (drops both tables, recreates);
  fixture `conn` in `tests/conftest.py` (test DB, `DATABASE_URL_TEST` default `.../5434/book_study_test`, skips if down, resets schema).
- Schema:
  ```sql
  CREATE TABLE IF NOT EXISTS chunks (id serial PRIMARY KEY, node_path text NOT NULL, section_path text NOT NULL,
    chapter text NOT NULL, ord int NOT NULL, page_start int NOT NULL, page_end int NOT NULL, text text NOT NULL,
    embedding vector(1536) NOT NULL, tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED);
  CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
  CREATE TABLE IF NOT EXISTS attempts (id serial PRIMARY KEY, section_path text NOT NULL,
    asked_at timestamptz NOT NULL DEFAULT now(), question text NOT NULL, user_answer text NOT NULL,
    score smallint NOT NULL CHECK (score BETWEEN 0 AND 2), feedback text NOT NULL);
  ```
  No vector index (≈1,500 rows; exact scan is fast).

- [ ] **Step 1:** `uv add pypdf`; add the gitignore line; write compose (copy `chat_topic_clustering/docker-compose.yml` shape, name `book-study`, port `5434:5432`, DB `book_study`, init script creating `book_study_test`).
- [ ] **Step 2: Write failing test** `test_init_db_creates_tables`: after `init_db`, `select count(*) from chunks` and `from attempts` both return 0; inserting an attempt with `score=3` raises `psycopg.errors.CheckViolation`.
- [ ] **Step 3:** `docker compose -f agents/book_study/docker-compose.yml up -d`; run `uv run pytest agents/book_study/tests/test_db.py -v` → FAIL (module missing).
- [ ] **Step 4:** Implement `config.py`, `db.py`, `schema.sql` (mirror `chat_topic_clustering`).
- [ ] **Step 5:** Run the test → PASS.
- [ ] **Step 6: Commit** `feat: book_study package scaffold and schema`.

### Task 2: Outline → nodes (pure)

**Files:** Create `agents/book_study/outline.py`, `tests/test_outline.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class OutlineEntry: title: str; page: int; depth: int   # page 1-based, depth 0 = chapter/top level
  @dataclass(frozen=True)
  class Node: path: str; section_path: str; chapter: str; page_start: int; page_end: int; text: str
  SKIP_TITLES: frozenset[str]   # top-level titles that aren't study material
  def build_nodes(pages: list[str], entries: list[OutlineEntry]) -> list[Node]
  ```
- `path` joins the titles from the root with `" › "`. `section_path` = first two levels of `path`; a depth-0 node's own text gets `section_path = f"{chapter} › Introduction"`. `chapter` = depth-0 title.
- Cut rule: for each entry, find its title on its start page (normalise whitespace and curly/straight quotes, case-insensitive); the node's text runs from that heading (exclusive of the heading line) to the next entry's cut point. Not found → cut at the start of that page and `logging.warning`. Entries under a skipped top-level title, and nodes with empty text, are dropped.
- `SKIP_TITLES`: builder fills from the real outline (copyright, table of contents, index, about the author, colophon, O'Reilly ads); Preface is kept. Do not hard-code book text beyond these titles.

- [ ] **Step 1: Failing tests** using synthetic pages (invented text, e.g. `"Alpha\nintro words\nBeta\nbeta words"`):
  - `test_two_subsections_on_one_page`: entries `A`(p1,d0), `A1`(p1,d1), `A2`(p1,d1) → three nodes; `A1.text` contains only A1's words; A's intro text goes to node `A` with `section_path == "A › Introduction"`.
  - `test_node_spans_pages`: a node starting mid-page 1 and ending mid-page 3 has `page_start == 1`, `page_end == 3`, text from all three pages.
  - `test_section_path_rolls_up`: depth-2 entry `A › A1 › A1a` has `section_path == "A › A1"`.
  - `test_heading_missing_falls_back_to_page_start` (Review Focus 2): title absent from page → node starts at page start; `caplog` has a warning naming the title.
  - `test_skip_titles_dropped`: a top-level `"Index"` entry and its children produce no nodes.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement `build_nodes`.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat: cut book text into outline nodes`.

### Task 3: Chunking (pure)

**Files:** Create `agents/book_study/chunk.py`, `tests/test_chunk.py`

**Interfaces:**
- Produces: `def chunk_text(text: str, max_tokens: int = 500, overlap: int = 50) -> list[str]` (tiktoken `cl100k_base`).
- Packs whole paragraphs (split on blank lines) up to `max_tokens`; a paragraph longer than `max_tokens` is split by tokens; each chunk after the first starts with the last `overlap` tokens of the previous one.

- [ ] **Step 1: Failing tests:** `test_short_text_one_chunk`; `test_chunks_respect_max_tokens` (every chunk ≤ 500 + 50 tokens); `test_overlap_carried` (chunk 2 begins with the tail of chunk 1); `test_paragraph_boundaries_kept` (no chunk starts mid-paragraph unless that paragraph alone exceeds the limit); `test_empty_text_no_chunks`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat: paragraph-aware token chunking`.

### Task 4: Ingest into Postgres

**Files:** Create `agents/book_study/models.py`, `agents/book_study/ingest.py`, `tests/test_ingest.py`

**Interfaces:**
- Consumes: `build_nodes`, `chunk_text`, `db.connect`.
- Produces:
  ```python
  EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]
  async def embed_documents(texts: list[str]) -> list[list[float]]   # models.py, Embedder(config.EMBED_MODEL)
  async def embed_query(text: str) -> list[float]                    # models.py
  def read_pdf(path: Path) -> tuple[list[str], list[OutlineEntry]]   # pypdf; walks reader.outline recursively
  async def ingest(conn, pdf: Path, embed: EmbedFn = embed_documents, batch: int = 100) -> int  # returns chunk count
  ```
- `ingest` embeds everything first, then in one transaction `DELETE FROM chunks` and inserts. Never touches `attempts`. `read_pdf` raises `ValueError("PDF has no bookmarks")` if the outline is empty.

- [ ] **Step 1: Failing tests** (DB, with a fake `embed` returning `[0.0]*1536` vectors and `read_pdf` monkeypatched to return synthetic pages/entries):
  - `test_ingest_stores_chunks_with_citations`: rows have `node_path`, `section_path`, page range set; returns row count.
  - `test_reingest_replaces_chunks` : running twice leaves the same count, not double.
  - `test_reingest_keeps_attempts` (Review Focus 4): an inserted attempt survives a re-ingest.
  - `test_read_pdf_requires_outline`: a pypdf-written blank PDF with no outline raises `ValueError`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat: ingest PDF into pgvector`.

### Task 5: Hybrid search

**Files:** Create `agents/book_study/search.py`, `tests/test_search.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Hit: node_path: str; section_path: str; page_start: int; page_end: int; text: str
  def rrf(rankings: list[list[int]], k: int = 60) -> list[int]            # chunk ids, best first
  def search(conn, query: str, query_vec: list[float], k: int = 6, n: int = 30,
             section_prefix: str | None = None) -> list[Hit]
  ```
- Vector leg: `ORDER BY embedding <=> %s LIMIT n`; text leg: `websearch_to_tsquery('english', query)`, `ORDER BY ts_rank DESC LIMIT n`. `section_prefix` filters `section_path LIKE prefix || '%'` (escape `%`/`_`).

- [ ] **Step 1: Failing tests:** `test_rrf_prefers_items_in_both_lists` (id in both lists at rank 2 beats id at rank 1 in one list); `test_search_keyword_leg_finds_exact_term` (DB: rows with orthogonal fake vectors, query text `"LoRA"` returns the row containing it); `test_search_section_prefix_filters`; `test_search_empty_db_returns_empty`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat: hybrid vector + full-text search with RRF`.

### Task 6: Mastery and quiz selection

**Files:** Create `agents/book_study/mastery.py`, `tests/test_mastery.py`

**Interfaces:**
- Produces:
  ```python
  def record_attempt(conn, section_path: str, question: str, user_answer: str, score: int, feedback: str) -> None
  def mastery(conn) -> dict[str, float | None]   # every current section_path (from chunks) → mean of last 3 scores, None if unseen
  def pick_section(conn, scope: str | None, rng: random.Random) -> str | None
  ```
- `pick_section` candidates: current sections whose `section_path` starts with `scope` (case-insensitive) or, failing that, contains it; `None` scope = whole book. Weight: unseen 3, mastery < 1.5 → 3, < 2 → 2 (anything below "got it"), mastered (2.0) → 0.5. Weighted choice with `rng`.

- [ ] **Step 1: Failing tests:** `test_mastery_last_three_only`; `test_unseen_is_none`; `test_pick_section_favours_weak` (seeded rng, 1,000 picks between a weak and a mastered section → weak chosen > 70%); `test_pick_section_respects_scope`; `test_pick_section_unknown_scope_returns_none` (Review Focus 3); `test_orphan_attempts_hidden` (Review Focus 4: attempt on a path not in `chunks` absent from `mastery()`).
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** `feat: per-section mastery and weighted quiz picks`.

### Task 7: Study agent, CLI and README

**Files:** Create `agents/book_study/agent.py`, `agents/book_study/cli.py`, `agents/book_study/README.md`, `tests/test_agent.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: `search`, `embed_query`, `pick_section`, `record_attempt`, `mastery`, `ingest`, `db`.
- Produces:
  ```python
  @dataclass
  class Deps: conn: psycopg.Connection; rng: random.Random
  def study_agent() -> Agent[Deps, str]        # @cache; model config.CHAT_MODEL
  # tools on the agent:
  async def search_book(ctx, query: str, chapter: str | None = None) -> str     # formatted hits with [path, p. N]
  async def start_quiz(ctx, scope: str | None = None) -> str                     # section_path + its passages, or "no section matches <scope>"
  def record_grade(ctx, section_path: str, question: str, user_answer: str, score: Literal[0, 1, 2], feedback: str) -> str
  def main(argv: list[str]) -> int             # subcommands: init-db, ingest <pdf>, chat, progress
  ```
- Instructions (the copy that matters): answer only from `search_book` passages and cite `[section path, p. N]` for each claim; if the passages don't cover it, say "The book doesn't cover this" before anything else and label outside knowledge; quiz questions test understanding (explain/why/compare/when), never trivia; one question at a time; after the user answers, grade 0 missed / 1 partial / 2 got it, say what was right and what was missed with a citation, then call `record_grade`; the user can ask follow-ups mid-quiz and resume with "next".
- `chat` REPL: `input("you> ")`, run with `message_history=result.all_messages()`, print output; `exit`/`quit`/EOF ends. `progress` prints chapter → section → mastery (`unseen`, `0.0`–`2.0`) sorted weakest first within each chapter.
- Error handling at the CLI boundary: missing `OPENAI_API_KEY` or Codex auth error → one line naming the fix, exit 1; DB unreachable → "Postgres not running: docker compose -f agents/book_study/docker-compose.yml up -d", exit 1.

- [ ] **Step 1: Failing tests** (use `study_agent().override(model=FunctionModel(...))` / `TestModel`, monkeypatch `embed_query`):
  - `test_record_grade_tool_persists` : a FunctionModel that calls `record_grade(..., score=1)` → one row in `attempts`.
  - `test_start_quiz_unknown_scope_message`: tool returns text containing "no section matches".
  - `test_search_book_formats_citations`: output contains `[A › A1, p. 3]`-style citations.
  - `test_chat_refuses_empty_db` (Review Focus 1): `main(["chat"])` on empty DB returns 1 and prints the ingest hint.
  - `test_missing_openai_key_message` (Review Focus 5): with `OPENAI_API_KEY` unset, `main(["ingest", "x.pdf"])` returns 1 and prints a line naming `OPENAI_API_KEY`.
  - `test_progress_lists_weakest_first`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement agent, CLI, README (setup, commands, local-only data note). **Step 4:** Run `uv run pytest agents/book_study -v` → PASS.
- [ ] **Step 5: Commit** `feat: book_study chat agent with quiz and progress`.

### Task 8: Live ingest of the book and smoke test

**Files:** Create `agents/book_study/tests/test_e2e.py` (marker `e2e`)

- [ ] **Step 1:** `test_live_answer_cites_book` (`e2e`): needs ingested DB + credentials, else skip; ask "What is RAG?" through `study_agent()` → output contains `p.`.
- [ ] **Step 2:** Fill `SKIP_TITLES` from the real outline (print top-level titles; titles only, no text).
- [ ] **Step 3:** Run `uv run --env-file /Users/yichizhang/code/agent-pydantic/.env python -m agents book_study init-db` then `... ingest "/Users/yichizhang/Desktop/AI Engineering by Chip Huyen.pdf"`. Expected: ~1,000–2,000 chunks, fallback warnings on few headings (list the count). Cost ≈ 1¢.
- [ ] **Step 4:** Run `uv run --env-file ... pytest agents/book_study -m e2e -v` → PASS. Spot-check `chat` with one question and one quiz round; run `progress`.
- [ ] **Step 5:** `git status` shows no book-derived files. **Commit** `test: live smoke test for book_study`.
