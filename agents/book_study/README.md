# book_study

A terminal study partner for your own PDF copy of a book. It answers questions only from the book, citing
`[section path, p. N]`, and quizzes you one question at a time, favouring the sections you know least.

## Setup

```sh
docker compose -f agents/book_study/docker-compose.yml up -d   # Postgres + pgvector on localhost:5434
uv sync
codex login                                                    # chat and grading run on your Codex subscription
```

Put `OPENAI_API_KEY=...` (used for embeddings) in the main checkout's `.env`. Worktrees have no `.env`, so every
command below passes it with `--env-file <main checkout>/.env`.

## Commands

```sh
uv run --env-file <main checkout>/.env python -m agents book_study init-db         # create tables (safe to re-run)
uv run --env-file <main checkout>/.env python -m agents book_study ingest book.pdf  # replace the book; quiz history is kept
uv run --env-file <main checkout>/.env python -m agents book_study chat            # ask questions, or "quiz me on chapter 3"
uv run --env-file <main checkout>/.env python -m agents book_study progress        # mastery per section, weakest first
```

In `chat`, answer a quiz question to have it graded 0 (missed), 1 (partial) or 2 (got it); ask follow-ups any time
and say `next` for the next question. `exit`, `quit` or Ctrl-D ends the session. A section's mastery is the mean of
its last three grades; `progress` shows `unseen` for sections never asked.

The PDF needs bookmarks (an outline): chapters and sections come from them.

## Cost

- Embedding the whole book (`ingest`): about $0.005 with `text-embedding-3-small`.
- Each question you ask (one query embedding): about $0.0000004.
- Chat and grading: on your Codex subscription, no API charge.

## Your data stays local

The Postgres volume (`book-study_pgdata`) holds the book's text and your quiz history. Nothing derived from the book
goes in git: tests use invented text, and `agents/book_study/data/` is gitignored for any local files.
