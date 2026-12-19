# Book study projects: design

## Intent

`book_study` is a study partner for one PDF book. The user is preparing for job interviews and studies different
material for different kinds of rounds: agentic system design from Hello Interview (a paid site they are signed in to) plus
books and blog posts, AI engineering from the book already ingested. They want a **project** per area of prep, holding
any number of **sources** (PDF books, Hello Interview lessons, blog posts), and to chat and quiz within one project
across all its sources.

Success: `chat --project "System design"` answers "how does consistent hashing help with hot shards?" from Hello
Interview and a book together, citing each, and "quiz me" picks the weakest lesson or section across the project.

## Goals, non-goals, anti-goals

Goals
- Projects that each hold several sources; add, re-ingest or remove one source without touching the others.
- Capture web pages, including Hello Interview behind the user's login, into local files with Playwright.
- Ingest those pages and PDFs into one search index per project; answers and grades cite source, section, and a page
  number (PDF) or URL (web).
- Mastery and weighted quiz picks work across all of a project's sources.
- The existing AI Engineering book and its quiz history move into a project without loss or re-embedding.

Non-goals (for now)
- Mock interview mode ("design a ride-sharing app", interviewer pushback, rubric scoring). It is the likely next step;
  this design keeps sources clean enough to add it later but does not build it.
- Searching across projects. A chat is in exactly one project.
- Scheduled or automatic re-capture; the user reruns `capture-web` when they want fresh content.
- Images and diagrams on web pages (text only, as for PDFs).

Anti-goals (a failure even if it runs)
- Any captured or ingested content, or the browser profile holding the login, in git.
- Page text passing through an LLM during capture. Capture is plain Playwright code: page to disk, verbatim.
- Losing the existing quiz history.
- Answers that blend sources without saying which source each claim came from.
- Hammering the site: capture is sequential with a delay, and capped.

## Constraints

- Same package, `agents/book_study/`, same Postgres + pgvector container, same models (Codex chat, OpenAI
  `text-embedding-3-small`), same CLI dispatcher.
- Playwright is already installed (`pydantic-ai-harness[playwright]`, playwright 1.65, Chromium present). Use its
  Python API directly; the repo's browser *agent* is not used (it closes its browser each turn and would make a model
  retype pages).
- The user signs in to Hello Interview themselves in the window Playwright opens. Code never handles the password.
- Everything captured lives under the already-gitignored `agents/book_study/data/`.

## Approaches considered

Capture of Hello Interview:
- **A. Playwright with a saved login, run by our code (picked).** A persistent browser profile in
  `data/browser-profile/` keeps the session; first run opens a visible window for the user to sign in. Repeatable,
  verbatim, no token cost. Cost: re-sign-in when the session expires; extraction needs fixing if the site's layout
  changes.
- B. Claude reads pages through the user's Chrome and writes them to files. Rejected: the paid text would pass through
  the assistant, which won't copy it verbatim; also slow and not repeatable.
- B2. The user saves pages by hand. Rejected: a few hundred pages of manual work per refresh.
- C. Browser cookies copied into plain HTTP fetches. Rejected: fragile, and pages built client-side come back empty.

Practice mode: recall quizzes first (today's quiz over the new sources); mock interview problems later (non-goal
above). The user did not pick between these; this order is the assistant's call.

## Design

### Data model

```sql
CREATE TABLE projects (id serial PRIMARY KEY, name text NOT NULL UNIQUE,
                       created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE sources  (id serial PRIMARY KEY,
                       project_id int NOT NULL REFERENCES projects ON DELETE CASCADE,
                       name text NOT NULL,                     -- "AI Engineering", "Hello Interview"
                       kind text NOT NULL CHECK (kind IN ('pdf', 'web')),
                       origin text NOT NULL,                   -- PDF path or capture folder
                       ingested_at timestamptz NOT NULL DEFAULT now(),
                       UNIQUE (project_id, name));
-- chunks: add source_id int NOT NULL REFERENCES sources ON DELETE CASCADE, url text;
--         page_start / page_end become nullable (web chunks have none).
-- attempts: add source_id int NOT NULL REFERENCES sources ON DELETE CASCADE.
```

- chunks and attempts also gain `section_key text NOT NULL`: the section's stable identity. For PDF sections it equals
  `section_path`; for web it is the lesson's canonical URL (no query or fragment). A section is identified by
  `(source_id, section_key)`, so two sources may both have an "Introduction", two web pages may share a title, and a
  lesson renamed on the site keeps its quiz history on re-capture. `section_path` stays for display, citations and
  scope matching. Mastery, `pick_section`, `record_grade` and recent-question lookups all key on the pair.
  (Assistant's call.)
- Re-ingesting a source deletes and re-inserts only that source's chunks, in one transaction, and keeps its
  `sources.id`, so its attempts survive (as re-ingesting the book does today).
- Removing a source deletes its chunks and attempts (cascade). Assistant's call: removal is explicit, and orphaned
  attempts would point at sections that no longer exist.

### Migration of the existing book

`init_db` detects the old schema (chunks without `source_id`) and, in one transaction: creates project
"AI engineering" and source "AI Engineering" (`kind = 'pdf'`, origin unknown → `''`), adds the new columns, and sets
`source_id` (and `section_key = section_path`) on every existing chunk and attempt. No re-embedding. Assistant's call on the names; the user can rename
with `project rename` / `source rename` if those exist, or the builder can make the names flags on a one-off
`migrate` command instead. Either is fine as long as history is kept.

### Capture (`capture-web`)

```
python -m agents book_study capture-web <start-url> --source "Hello Interview" [--prefix PATH] [--exclude SEG ...] [--single] [--max-pages N]
```

- Launches Chromium with a persistent context at `data/browser-profile/`, headed. If the start page shows a sign-in
  wall (builder decides how to detect it, e.g. a known login URL or selector), it waits for the user to sign in and
  press Enter in the terminal.
- Crawls breadth-first from the start URL, following only same-origin links whose path starts with `--prefix`
  (default: the start URL's parent directory). `--single` saves only the start page,
  for a blog post. Sequential, ~1 s delay between pages, stops at `--max-pages`. Several captures can feed one
  source (more Hello Interview sections, or one blog post at a time into a "Blog posts" source).
- For each page, extracts the main content as Markdown: headings (`#`..`####`), paragraphs, lists, code blocks and
  tables as text; drops nav, footer, sidebars. Writes `data/web/<source-slug>/<url-slug>.md` with front matter
  `title`, `url`, `captured_at`. Files are named by URL slug, so a capture adds new pages to the folder and
  overwrites only pages it fetched again; `--replace` empties the folder first. (Assistant's call.) Ingest reads the
  whole folder, so it always reflects every capture so far.
- Prints pages saved, pages skipped (and why), and the folder. It does not ingest; that is a separate step so a bad
  capture can be inspected first.

Scope for Hello Interview (user's decision): only the **Agentic System Design** track, every page under
`https://www.hellointerview.com/learn/agentic-system-design/` (its in-a-hurry intro, lessons and problem breakdowns),
into one "Hello Interview" source. Start URL:
`https://www.hellointerview.com/learn/agentic-system-design/in-a-hurry/introduction`, with
`--prefix /learn/agentic-system-design/`. Problem breakdowns are quizzed as recall material for now; their Markdown
files stay whole on disk, so the later mock interview mode can read them as problems without re-capturing. Other Hello
Interview tracks are out of scope.

Pages in the track's navigation on 2026-12-18 (11 pages; `--max-pages` default 50 is ample):

| Group | Page | Path under `/learn/agentic-system-design/` |
|---|---|---|
| In a hurry | Introduction | `in-a-hurry/introduction` |
| In a hurry | Delivery Framework | `in-a-hurry/delivery` |
| Core concepts | LLM Fundamentals | `core-concepts/llm-fundamentals` |
| Core concepts | Context Engineering | `core-concepts/context-engineering` |
| Core concepts | Agents & Harnesses | `core-concepts/agents-and-harnesses` |
| Core concepts | RAG | `core-concepts/rag` |
| Evals | Evals | `evals` |
| Problem breakdowns | AI Code Review Bot | `problem-breakdowns/code-review-bot` |
| Problem breakdowns | Support Agent | `problem-breakdowns/support-agent` |
| Problem breakdowns | Personal Assistant | `problem-breakdowns/personal-assistant` |
| Problem breakdowns | Incident Investigation Agent | `problem-breakdowns/incident-investigation-agent` |

`vote` ("Vote For New Content") is under the same prefix but is not a lesson: capture takes `--exclude vote` (path
segments to skip). New pages the site adds under the prefix are picked up on the next capture.

How to find "main content" on Hello Interview is left to the builder, verified against a few real pages (run headed,
check the saved Markdown by eye). A generic fallback (`<main>`, `<article>`) should work for blog posts.

### Ingest

```
python -m agents book_study project create "System design"
python -m agents book_study ingest --project "System design" book.pdf --source "Designing Data-Intensive Applications"
python -m agents book_study ingest --project "System design" data/web/hello-interview --source "Hello Interview"
```

- A `.pdf` path goes through today's pipeline (bookmarks → outline nodes → chunks). A folder goes through a new
  Markdown reader: each file is one page; its headings give the outline the way PDF bookmarks do today.
- Web outline: node path `page title › heading › sub-heading`; section path (the mastery unit) is the **page**, i.e.
  one lesson. Chapter equivalent is also the page, so "quiz me on consistent hashing" resolves to that lesson.
  Assistant's call: a Hello Interview lesson is the natural unit to be weak or strong on.
- `--source` defaults to the PDF's or folder's base name. Same chunker, same embeddings, same refusal to ingest a
  source that produced no text.

### Search, chat and quiz

- `chat --project NAME` and `progress --project NAME`. `--project` may be omitted when exactly one project exists.
- `search_book` becomes `search_sources(query, source=None, section=None)`: hybrid search limited to the project's
  sources, optionally one source and/or one chapter/lesson. RRF unchanged.
- Each passage is labelled for the model with its source: PDF `[AI Engineering › 3. Evaluation › Metrics, p. 112]`,
  web `[Hello Interview › Consistent Hashing › Virtual nodes](https://…)`. Instructions: cite every claim this way,
  and say when sources disagree.
- `start_quiz(scope)` resolves scope against source names, chapters and lesson titles within the project; weighted
  pick over `(source_id, section_path)` as today.
- `progress` groups by source, then chapter/lesson, weakest first.

### Evals

Existing retrieval and answer cases keep passing against the migrated "AI engineering" project (they gain a project
argument, default that project). Adding Hello Interview cases is left to the builder once content is captured; same
three measures (accuracy, time, cost), cases stay in gitignored `data/`.

## Left to the builder

- Detecting the sign-in wall and extracting Hello Interview's main content (verify on real pages).
- HTML → Markdown conversion: a small hand-rolled walker over Playwright's DOM or an existing package; prefer
  nothing new if a few dozen lines do it.
- Exact CLI flag names beyond those above, and whether migration runs in `init_db` or as a `migrate` command.
- Chunk size for web pages (start with the PDF settings).
- README update: projects, capture, and that captured content and the browser profile stay local.

## Addendum (2026-12-18): name `tutor`, shared Supabase database

User's decisions: the agent is renamed **`tutor`** (package `agents/tutor/`, command `python -m agents tutor …`).
All agents in this repo will share one Supabase Postgres database (project `agent-pydantic`), each agent in its own
schema named after it: this agent's tables live in schema **`tutor`**.

Assistant's calls:
- Connection: the shared `DATABASE_URL` in the main checkout's `.env` (other agents already read `DATABASE_URL`)
  points at Supabase's session pooler or direct connection (port 5432; the transaction pooler does not keep a
  connection's `search_path`). `connect()` sets `search_path` to `tutor, extensions, public` so the code's
  unqualified table names resolve to the `tutor` schema and `vector` resolves wherever the extension lives
  (`extensions` on Supabase). `init_db` creates the schema if missing; the `vector` extension is created only if it
  is not installed anywhere.
- Local Docker Postgres stays for tests (and as the source of the one-time copy). Its container, volume and database
  names (`book-study`, `book_study`, `book_study_test`) are kept unchanged: the volume holds the only embedded copy
  of the book.
- Legacy data: `init_db` sees the old single-book tables in `public` and moves them into `tutor`
  (`ALTER TABLE … SET SCHEMA`) before the single-book migration runs.
- Copy to Supabase is a live, one-time step with standard tools (`pg_dump --schema=tutor` from the local container,
  restored into Supabase), not code. Other agents moving to their schemas is separate work.
