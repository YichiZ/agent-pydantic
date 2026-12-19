# Book study projects Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let `book_study` hold several projects, each with several sources (PDF books and captured web pages), and
capture Hello Interview's Agentic System Design track with Playwright under the user's own login.

**Architecture:** Two new tables (`projects`, `sources`); `chunks` and `attempts` gain `source_id` and
`section_key`. Ingest replaces one source's chunks at a time, from a PDF (today's pipeline) or a folder of captured
Markdown (new reader). A new `capture.py` drives Playwright with a persistent profile and writes one Markdown file per
page. Search, quiz and progress are scoped to one project.

**Tech Stack:** Python 3.13, psycopg 3 + pgvector, Pydantic AI, Playwright (sync API, already installed via
`pydantic-ai-harness[playwright]`), PyYAML for front matter. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-12-18-book-study-projects-design.md`

## Global Constraints

- No new dependencies. HTML → Markdown is a small JS walker run with `page.evaluate`; front matter is YAML.
- Everything captured, the browser profile, and eval cases live under gitignored `agents/book_study/data/`:
  captures in `data/web/<source-slug>/`, profile in `data/browser-profile/`.
- Capture never sends page text to a model. The user signs in themselves; code never handles a password.
- Capture is sequential with ~1 s between pages; default `--max-pages 50`.
- Tests use invented text only; never Hello Interview or book text.
- Existing quiz history must survive migration; no re-embedding.
- Tests: `uv run --env-file /Users/yichizhang/code/agent-pydantic/.env pytest agents/book_study -q` with
  `docker compose -f agents/book_study/docker-compose.yml up -d`. Live steps that cost money (embeddings) or touch
  Hello Interview are marked **ask first**.
- Commit messages: conventional (`feat:`, `fix:`, `test:`, `docs:`), ending with
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Re-ingesting one source must leave other sources' chunks and all attempts intact → test in Task 2.
2. Two sources with the same section title ("Introduction") must keep separate mastery → test in Task 4.
3. A lesson renamed between captures (same URL, new title) keeps its attempts → test in Task 4.
4. Crawl must not leave the prefix, follow `#fragment`/`?query` duplicates, or visit excluded segments → test in Task 6.
5. A capture that lands on a sign-in page must not save it as a lesson → test in Task 6 (`is_signin_url`).

---

## File Structure

| File | Change |
|---|---|
| `agents/book_study/db.py` | schema, migration, project/source helpers, project-scoped search and mastery |
| `agents/book_study/ingest.py` | per-source ingest; `Node` gains `url`/`section_key`; dispatch PDF vs folder |
| `agents/book_study/web.py` (new) | read captured Markdown folder → `Node`s |
| `agents/book_study/capture.py` (new) | Playwright crawl → Markdown files |
| `agents/book_study/agent.py` | `Deps.project_id`; `search_sources`, `start_quiz`, `record_grade` scoped |
| `agents/book_study/cli.py` | `project`, `ingest --project --source`, `remove-source`, `capture-web`, `--project` on chat/progress |
| `agents/book_study/evals.py` | `--project` (default "AI engineering") |
| `agents/book_study/README.md` | projects, capture, local-only data |
| tests | `test_db.py`, `test_ingest.py`, `test_web.py` (new), `test_capture.py` (new), `test_agent.py`, `test_cli.py` |

---

### Task 1: Schema, migration, projects and sources

**Files:** Modify `agents/book_study/db.py`; Test `agents/book_study/tests/test_db.py`

**Interfaces — Produces:**
- `SCHEMA` creates `projects`, `sources` (per spec), and `chunks`/`attempts` with `source_id int NOT NULL REFERENCES
  sources ON DELETE CASCADE`, `section_key text NOT NULL`; `chunks.url text`; `chunks.page_start/page_end` nullable.
- `init_db(conn)` also migrates the old schema (see Step 3). `reset_schema` drops all four tables.
- `create_project(conn, name: str) -> int` (raises `ValueError` if it exists)
- `project_id(conn, name: str | None) -> int` — `None` resolves to the only project; raises `ValueError` listing
  projects when the name is unknown or `None` is ambiguous/empty.
- `list_projects(conn) -> list[tuple[str, int]]` — (name, source count)
- `upsert_source(conn, project_id: int, name: str, kind: Literal["pdf", "web"], origin: str) -> int` — keeps the id
  of an existing `(project_id, name)`, updates `origin`, `ingested_at`.
- `remove_source(conn, project_id: int, name: str) -> None` (raises `ValueError` if missing)
- `MIGRATED_PROJECT = "AI engineering"`, `MIGRATED_SOURCE = "AI Engineering"`

- [ ] **Step 1: Write failing tests**

```python
def test_create_and_resolve_project(conn):
    pid = db.create_project(conn, "System design")
    assert db.project_id(conn, "System design") == pid
    assert db.project_id(conn, None) == pid           # only one project
    db.create_project(conn, "Other")
    with pytest.raises(ValueError, match="System design"):
        db.project_id(conn, None)                      # ambiguous: lists names

def test_upsert_source_keeps_id(conn):
    pid = db.create_project(conn, "P")
    a = db.upsert_source(conn, pid, "Book", "pdf", "a.pdf")
    assert db.upsert_source(conn, pid, "Book", "pdf", "b.pdf") == a

def test_remove_source_cascades(conn):  # insert a chunk + attempt for the source, remove it, both gone

def test_migrates_single_book_schema(conn):
    # Build the old schema by hand (old SCHEMA text: chunks/attempts without source_id), insert 2 chunks and 1 attempt,
    # run db.init_db(conn), then:
    pid = db.project_id(conn, "AI engineering")
    assert conn.execute("SELECT count(*) FROM chunks WHERE source_id IS NOT NULL AND section_key = section_path").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM attempts WHERE source_id IS NOT NULL").fetchone()[0] == 1
    db.init_db(conn)  # idempotent
```

- [ ] **Step 2: Run** `pytest agents/book_study/tests/test_db.py -q` → new tests FAIL.
- [ ] **Step 3: Implement.** Migration in `init_db`: if table `chunks` exists and has no `source_id` column
  (`information_schema.columns`), in one transaction create `projects`/`sources`, insert the migrated project and
  source (`kind 'pdf'`, origin `''`), `ALTER TABLE` to add the columns, `UPDATE` both tables to set `source_id` and
  `section_key = section_path`, then `SET NOT NULL`, add FKs, drop NOT NULL on page columns, add `url`. Then run
  `SCHEMA` (all `IF NOT EXISTS`). Existing search/mastery functions are updated in Task 4; until then keep their
  tests green by leaving their SQL unchanged.
- [ ] **Step 4: Run** the db tests → PASS; full suite: other tests may fail only where they insert chunks without
  `source_id`. Fix those test helpers (`add()` in `test_agent.py`, inserts in `test_db.py`) to create a project and
  source first and pass `source_id`, `section_key`. Full suite PASS.
- [ ] **Step 5: Commit** `feat: projects and sources tables, migrate the single-book schema`

### Task 2: Per-source PDF ingest

**Files:** Modify `agents/book_study/ingest.py`; Test `agents/book_study/tests/test_ingest.py`

**Interfaces:**
- Consumes: `upsert_source`, `project_id` (Task 1).
- Produces: `Node` gains `url: str | None = None` and `section_key: str = ""` (empty → use `section_path`);
  `ingest(conn, source_id: int, path: Path, embed=..., batch=100) -> int` replaces chunks `WHERE source_id = %s`
  only, writing `source_id`, `section_key`, `url`. `path` is a PDF file or a folder (folder → `web.read_nodes`,
  Task 3; until then raise `ValueError("not a PDF")` for non-PDF).

- [ ] **Step 1: Write failing tests** (update `run()` to create project + source and pass `source_id`)

```python
def test_reingest_one_source_keeps_other_sources(conn):
    pid = db.create_project(conn, "P")
    a, b = db.upsert_source(conn, pid, "A", "pdf", ""), db.upsert_source(conn, pid, "B", "pdf", "")
    run(conn, a); run(conn, b)
    db.record_attempt(conn, a, "Alpha", "Alpha", "q", "x", 1, "f")   # Task 4 signature; see note
    run(conn, a)
    assert conn.execute("SELECT count(*) FROM chunks WHERE source_id = %s", (b,)).fetchone()[0] > 0
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
```
  Note: until Task 4 changes `record_attempt`, insert the attempt with raw SQL here.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the new `ingest` signature; `DELETE FROM chunks WHERE source_id = %s` in the same
  transaction as the insert; keep the empty-rows `ValueError`.
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: ingest replaces one source's chunks`

### Task 3: Read captured Markdown into nodes

**Files:** Create `agents/book_study/web.py`; Modify `agents/book_study/ingest.py` (folder dispatch); Test
`agents/book_study/tests/test_web.py`

**Interfaces:**
- Consumes: `Node`, `SEP` (Task 2).
- Produces: `read_nodes(folder: Path) -> list[Node]`. Each `*.md` file (sorted by name) has YAML front matter
  `title`, `url`, `captured_at`, then Markdown. Nodes: one per heading block; `path = title › h2 › h3` (h1 equal
  to the title is not repeated; `####` and deeper stay in their parent's text); `section_path = chapter = title`;
  `section_key = url` with query and fragment stripped; `page_start = page_end = None`; text before the first
  heading becomes a node with `path = title`. Files without `url` front matter raise `ValueError(<file>)`.

- [ ] **Step 1: Write failing tests**

```python
PAGE = "---\ntitle: Widget Basics\nurl: https://ex.test/learn/w/basics#top\ncaptured_at: 2026-12-18\n---\n" \
       "intro words\n\n## Gears\ngear words\n\n### Small gears\nsmall words\n\n#### Detail\ndetail words\n"

def test_read_nodes_paths_and_keys(tmp_path):
    (tmp_path / "basics.md").write_text(PAGE)
    nodes = {n.path: n for n in web.read_nodes(tmp_path)}
    assert set(nodes) == {"Widget Basics", "Widget Basics › Gears", "Widget Basics › Gears › Small gears"}
    small = nodes["Widget Basics › Gears › Small gears"]
    assert "detail words" in small.text and small.section_path == "Widget Basics" == small.chapter
    assert small.section_key == small.url == "https://ex.test/learn/w/basics"
    assert small.page_start is None

def test_missing_url_rejected(tmp_path): ...       # ValueError naming the file
def test_ingest_folder_stores_url(conn, tmp_path): # ingest(conn, sid, tmp_path, embed=fake_embed) -> chunks.url set
```
- [ ] **Step 2: Run** `pytest agents/book_study/tests/test_web.py -q` → FAIL.
- [ ] **Step 3: Implement** `read_nodes` (split front matter on the `---` lines, `yaml.safe_load`; heading regex
  `^(#{1,3})\s+(.*)$` per line, ignoring lines inside fenced code blocks). Make `Node.page_start/page_end`
  `int | None`. In `ingest`, `path.is_dir()` → `web.read_nodes(path)`.
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: ingest a folder of captured web pages`

### Task 4: Project-scoped search, mastery and attempts

**Files:** Modify `agents/book_study/db.py`; Test `agents/book_study/tests/test_db.py`

**Interfaces:**
- Produces:
  - `Hit` gains `source: str`, `url: str | None`; `page_start/page_end: int | None`.
  - `search(conn, project_id: int, query, query_vec, k=6, n=30, source_id: int | None = None,
    section_prefix: str | None = None) -> list[Hit]` — both legs filter `source_id IN (project's sources)`.
  - `@dataclass(frozen=True) Section(source_id: int, source: str, section_key: str, section_path: str)`
  - `mastery(conn, project_id) -> dict[Section, float | None]` — keyed by `(source_id, section_key)`, the display
    `section_path` taken from current chunks (so a renamed lesson shows its new title with its old attempts).
  - `pick_section(conn, project_id, scope: str | None, rng) -> Section | None` — scope matched against
    `"{source} › {section_path}"` by prefix, else substring, case-insensitive.
  - `record_attempt(conn, source_id, section_key, section_path, question, user_answer, score, feedback) -> None`

- [ ] **Step 1: Write failing tests**

```python
def test_search_stays_in_project(conn):            # chunk in project P and in Q with same text; search(P) returns only P's
def test_same_title_two_sources_separate_mastery(conn):
    # sources A and B each with section "Introduction"; one attempt score 2 on A
    m = db.mastery(conn, pid)
    assert m[Section(a, "A", "Introduction", "Introduction")] == 2.0
    assert m[Section(b, "B", "Introduction", "Introduction")] is None
def test_renamed_lesson_keeps_attempts(conn):
    # web chunk section_key "https://ex.test/x", title "Old"; attempt recorded; re-ingest same url with title "New"
    assert db.mastery(conn, pid) == {Section(s, "Web", "https://ex.test/x", "New"): 1.0}
def test_pick_section_scope_matches_source_name(conn):  # scope "B" picks only B's sections
```
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Mastery SQL: rank attempts per `(source_id, section_key)`; left join from
  `SELECT DISTINCT source_id, section_key, section_path FROM chunks JOIN sources ... WHERE project_id = %s`.
- [ ] **Step 4: Run** db tests → PASS (agent/cli tests fixed in Tasks 5–6).
- [ ] **Step 5: Commit** `feat: search, mastery and quiz picks scoped to a project`

### Task 5: Agent tools scoped to a project

**Files:** Modify `agents/book_study/agent.py`; Test `agents/book_study/tests/test_agent.py`

**Interfaces:**
- Consumes: Task 4 functions.
- Produces: `Deps(conn, rng, project_id: int)`; tools `search_sources(query, source: str | None = None,
  chapter: str | None = None)`, `start_quiz(scope)`, `record_grade(source, section, question, user_answer, score,
  feedback)` where `source` and `section` are exactly the names `start_quiz` printed (`Source: …`, `Section: …`).
  `_format(hit)` → PDF `[Source › node_path, p. N]` (or `pp. N–M`), web `[Source › node_path](url)`.
- `INSTRUCTIONS`: "study partner for one project's sources" — cite every claim with the bracket label as given;
  name which source a claim comes from; say so when sources disagree; keep the existing quoting, "doesn't cover",
  and quiz rules.

- [ ] **Step 1: Write failing tests**

```python
def test_search_labels_web_and_pdf(conn):   # call_tool(conn, "search_sources", {"query": "gear"}) contains
                                            # "[Web › Widget Basics › Gears](https://ex.test/learn/w/basics)" and "[Book › Alpha, p. 3]"
def test_search_filters_by_source(conn):    # {"query": "gear", "source": "Book"} has no "https://"
def test_record_grade_unknown_section_retries(conn)  # existing test, now with source arg
def test_start_quiz_prints_source_and_section(conn)  # output starts "Source: Book\nSection: Alpha"
```
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** `record_grade` resolves `(source, section)` to `(source_id, section_key)` via chunks in
  the project; unknown → `ModelRetry`. Chapter resolution (`_resolve_chapter`) runs over the chosen source's chapters,
  or all project chapters when `source` is `None`.
- [ ] **Step 4: Run** full agent tests → PASS.
- [ ] **Step 5: Commit** `feat: study agent answers and quizzes across a project's sources`

### Task 6: Playwright capture

**Files:** Create `agents/book_study/capture.py`; Test `agents/book_study/tests/test_capture.py`

**Interfaces — Produces:**
- `in_scope(url: str, origin: str, prefix: str, exclude: set[str]) -> str | None` — normalized URL (no query,
  fragment, or trailing slash) if same origin, path starts with `prefix`, and no path segment in `exclude`; else None.
- `url_slug(url: str, prefix: str) -> str` — path after `prefix`, `/` → `--`, e.g.
  `core-concepts--rag`; empty → `index`.
- `is_signin_url(url: str) -> bool` — path contains `login`, `signin`, `sign-in` or `auth`.
- `EXTRACT_JS: str` — JS run by `page.evaluate`, returns `{title, markdown}` from `main` / `article` (fallback
  `body`), dropping `nav, header, footer, aside, script, style, button`; emits `#`–`####` headings, paragraphs,
  `-` list items, fenced `pre` blocks, and table rows as `| a | b |`.
- `capture(start_url: str, out_dir: Path, prefix: str | None, exclude: set[str], single: bool, max_pages: int,
  profile_dir: Path, wait_for_login: Callable[[], None] = lambda: input(...)) -> list[Path]` — BFS, headed
  persistent context, `page.wait_for_load_state("networkidle")`, 1 s sleep between pages; if the start page lands
  on a sign-in URL, calls `wait_for_login()` then reloads; a page that still lands on a sign-in URL is skipped and
  reported. Writes `out_dir/<url_slug>.md` with front matter `title`, `url`, `captured_at`.

- [ ] **Step 1: Write failing tests**

```python
P = "/learn/widgets/"
def test_in_scope():
    o = "https://ex.test"
    assert in_scope("https://ex.test/learn/widgets/a/b?x=1#h", o, P, {"vote"}) == "https://ex.test/learn/widgets/a/b"
    assert in_scope("https://ex.test/learn/widgets/vote", o, P, {"vote"}) is None
    assert in_scope("https://ex.test/learn/other/a", o, P, set()) is None
    assert in_scope("https://evil.test/learn/widgets/a", o, P, set()) is None
def test_url_slug(): assert url_slug("https://ex.test/learn/widgets/core/rag", P) == "core--rag"
def test_is_signin_url(): assert is_signin_url("https://ex.test/login?next=/x") and not is_signin_url("https://ex.test/learn/x")

@pytest.mark.browser
def test_capture_local_site(tmp_path):
    # Serve tmp_path/site with http.server on a free port: site/learn/widgets/a.html links to b.html and ../../other.html;
    # b.html has <nav>menu</nav><main><h1>B</h1><h2>Gears</h2><p>gear words</p><pre>x = 1</pre></main>.
    # capture(..., headless via env BOOK_STUDY_HEADLESS=1) writes a.md and b.md only; b.md has "## Gears", "gear words",
    # "```", no "menu"; front matter url ends in /learn/widgets/b.html
```
  `browser` marker registered in `conftest.py`; the test reads `BOOK_STUDY_HEADLESS=1` so it runs headless in tests.
- [ ] **Step 2: Run** `pytest agents/book_study/tests/test_capture.py -q` → FAIL.
- [ ] **Step 3: Implement** `capture.py` (sync Playwright, `chromium.launch_persistent_context(profile_dir,
  headless=os.environ.get("BOOK_STUDY_HEADLESS") == "1")`). Prefix default: start URL path up to its last `/`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: capture web pages to Markdown with Playwright`

### Task 7: CLI

**Files:** Modify `agents/book_study/cli.py`; Test `agents/book_study/tests/test_cli.py`

**Interfaces — Consumes:** Tasks 1–6. **Produces** commands:
- `project create NAME`, `project list`
- `ingest --project P [--source NAME] PATH` (PATH = PDF or capture folder; source defaults to the file stem or
  folder name; kind from PATH)
- `remove-source --project P NAME`
- `capture-web URL --source NAME [--prefix PATH] [--exclude SEG ...] [--single] [--max-pages 50] [--replace]` →
  `data/web/<slugified NAME>/`; prints saved count, skipped pages with reason, and the folder. No DB, no API key.
- `chat [--project P]`, `progress [--project P]` (progress grouped by source, then chapter/lesson, weakest first)
- Unknown/ambiguous project → one-line error listing projects, exit 1.

- [ ] **Step 1: Write failing tests** for each command's happy path and the ambiguous-project error, in the style
  of the existing `test_cli.py` (monkeypatched `ingest`, `capture.capture` and agent).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** `model=True` only for `ingest` and `chat`.
- [ ] **Step 4: Run** full suite → PASS.
- [ ] **Step 5: Commit** `feat: project, source and capture-web commands`

### Task 8: Evals, README, and live verification

**Files:** Modify `agents/book_study/evals.py`, `agents/book_study/README.md`, `agents/book_study/tests/test_evals.py`

- [ ] **Step 1:** `evals.py` takes `--project` (default `MIGRATED_PROJECT`) and passes `project_id` to `db.search`
  and `Deps`; `hit_rank` compares `section_path` as before. Update `test_evals.py`; run → PASS.
- [ ] **Step 2:** README: projects and sources, `capture-web` for the Agentic System Design track (start URL
  `https://www.hellointerview.com/learn/agentic-system-design/in-a-hurry/introduction`,
  `--prefix /learn/agentic-system-design/ --exclude vote`), sign-in on first run, that captures and the browser
  profile stay in gitignored `data/`, and the new commands. Commit `docs: book_study projects and web capture`.
- [ ] **Step 3: Migrate the real database (ask first).** Run `progress` against the main DB; expect project
  "AI engineering" with the book's sections and the existing grades.
- [ ] **Step 4: Live capture (ask first).** `capture-web` the start URL above with `--source "Hello Interview"`;
  the user signs in in the window. Expect 11 files matching the spec's page table; open two and check headings and
  body look right, no nav text. Do not print page text into the conversation.
- [ ] **Step 5: Live ingest and eval (ask first; embeddings cost cents).** `project create "Agentic system design"`,
  `ingest` the capture folder, then `evals --kind retrieval` on "AI engineering" must match the README baseline
  (hit@6 0.95). Record accuracy, time and cost in the README table.
- [ ] **Step 6:** Full test suite → PASS; commit.

### Task 9: Rename `book_study` to `tutor`

**Files:** `git mv agents/book_study agents/tutor`; update every import, `prog=` string, the CLI dispatcher name,
test imports, README and evals usage lines. Do not rename the Docker container, volume, or local database names
(`docker-compose.yml` `name: book-study`, `book_study`, `book_study_test`) and do not touch `docs/superpowers/`.
`.gitignore` entry becomes `agents/tutor/data/`. If `agents/book_study/data/` exists on disk (gitignored), move it to
`agents/tutor/data/`.

- [ ] **Step 1:** `grep -rn "book_study" --include=*.py --include=*.toml --include=*.md --include=*.yml . | grep -v docs/superpowers`
  lists only the intentionally kept names (compose project/DB names, DATABASE_URL defaults) afterwards.
- [ ] **Step 2:** `uv run python -m agents tutor --help` lists the commands; full suite PASS
  (`pytest agents/tutor -q`).
- [ ] **Step 3: Commit** `refactor: rename book_study to tutor`

### Task 10: Tables in the `tutor` schema

**Files:** Modify `agents/tutor/db.py`, `agents/tutor/tests/conftest.py`; Test `agents/tutor/tests/test_db.py`

**Interfaces — Produces:** `SCHEMA_NAME = "tutor"`; `connect(url=None)` connects with
`options="-c search_path=tutor,extensions,public"`; `init_db` runs `CREATE SCHEMA IF NOT EXISTS tutor`, creates the
`vector` extension only when `pg_extension` has none (in schema `extensions` if that schema exists, else `public`),
moves legacy `public.chunks`/`public.attempts` (old single-book tables) into `tutor` when `tutor.chunks` does not
exist, then runs the existing migration and `SCHEMA`. `reset_schema` drops schema `tutor` cascade and re-inits.

- [ ] **Step 1: Write failing tests**

```python
def test_tables_live_in_tutor_schema(conn):
    rows = conn.execute("SELECT table_schema FROM information_schema.tables WHERE table_name = 'chunks'").fetchall()
    assert ("tutor",) in rows and ("public",) not in rows

def test_legacy_public_tables_moved_and_migrated(conn):
    # drop schema tutor cascade; create old SCHEMA text (git show d031a46:agents/book_study/db.py) in public with
    # 2 chunks + 1 attempt; db.init_db(conn); then tutor.chunks has 2 rows with source_id set, public.chunks is gone,
    # project "AI engineering" exists.
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** full suite PASS.
- [ ] **Step 5:** README: Supabase setup — `DATABASE_URL` (session pooler or direct, port 5432) in the main
  checkout's `.env`, tables in schema `tutor`, Docker Postgres only for tests. **Commit** `feat: tutor tables in their
  own schema`
