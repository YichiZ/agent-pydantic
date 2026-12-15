# book_study

A terminal study partner for your own PDF copy of a book. It answers questions only from the book, citing
`[section path, p. N]`, and quizzes you one question at a time, favouring the sections you know least.

## Setup

```sh
docker compose -f agents/book_study/docker-compose.yml up -d   # Postgres + pgvector on localhost:5434
uv sync
codex login                                                    # chat and grading run on your Codex subscription
```

Put `OPENAI_API_KEY=...` (used for embeddings) in the main checkout's `.env`. In a worktree, either symlink it
(`ln -s <main checkout>/.env .env`; `.env` is gitignored) and drop `--env-file`, or pass it as below.

## Commands

```sh
uv run --env-file <main checkout>/.env python -m agents book_study ingest book.pdf  # replace the book; quiz history is kept
uv run --env-file <main checkout>/.env python -m agents book_study chat            # ask questions, or "quiz me on chapter 3"
uv run --env-file <main checkout>/.env python -m agents book_study progress        # mastery per section, weakest first
```

`exit`, `quit` or Ctrl-D ends a chat session.

## What you can ask

Talk to it in plain English; it decides when to search the book and when to quiz you. Run `progress` to see the
chapter and section names it knows.

**Questions about the book.** Every claim comes with a `[section path, p. N]` citation, so you can go back and read
it. If the book doesn't cover something, it says so first and labels anything it adds from outside the book.

- Concepts: "What is RAG?", "Explain how sampling temperature works."
- Comparisons: "When should I finetune instead of using RAG?", "How do the evaluation approaches differ?"
- Reasons: "Why would you try prompt engineering before finetuning?"
- Within one chapter: "In chapter 3, what metrics are discussed?" (chapter numbers or names both work)
- Follow-ups: "Give me an example of that.", "Which page was that on?"

**Quizzes.** One question at a time, testing understanding (explain, why, compare, when), not trivia.

- "Quiz me": picks from the whole book, favouring sections you haven't seen or keep missing.
- "Quiz me on chapter 4" or "Quiz me on evaluation": limits it to a chapter or topic.
- Answer in your own words. It grades 0 (missed), 1 (partial) or 2 (got it), says what you got right and what you
  missed with a citation, and saves the grade.
- Mid-quiz you can ask a follow-up ("why is that?") and then say `next` for another question.

**Your progress.** `progress` lists every section by chapter, weakest first: `unseen`, or the mean of your last three
grades (0.0–2.0). Re-ingesting the book keeps this history.

The bot can't see figures, and only knows table contents that the PDF's text layer has. It answers from one book; ask
it about something else and it will say the book doesn't cover it.

The PDF needs bookmarks (an outline): chapters and sections come from them.

## Cost

- Embedding the whole book (`ingest`): about $0.005 with `text-embedding-3-small`.
- Each question you ask (one query embedding): about $0.0000004.
- Chat and grading: on your Codex subscription, no API charge.

## Your data stays local

The Postgres volume (`book-study_pgdata`) holds the book's text and your quiz history. Nothing derived from the book
goes in git: tests use invented text, and `agents/book_study/data/` is gitignored for any local files.
