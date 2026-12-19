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

## Evals

```sh
uv run python -m agents.book_study.evals [--kind retrieval|answer|all]   # default all
```

Cases are in `agents/book_study/data/evals.json` (gitignored: they are tailored to the book). Each run prints a
summary and the failing case ids, and writes per-case detail to `agents/book_study/data/eval-runs/<timestamp>.json`.

- **Retrieval** (20 cases): does `db.search` (hybrid, k=6) return a chunk from the expected section? Reports hit@1,
  hit@6 and MRR@6, overall and per style: `term` (names the book's term; tests the keyword leg), `paraphrase` (avoids
  the book's terms; tests the vector leg), `scoped` (searched within one chapter), `cross` (answer spans two
  sections). Time is embed + SQL per query; cost is query embedding tokens at $0.02/1M.
- **Answer** (6 cases): one fresh `study_agent()` conversation per case on the real models. `cite`: the answer cites
  `[path, p. N]` in the expected section. `not_covered`: says "doesn't cover" before any citation. `quiz`: "quiz me
  on chapter 6" makes `start_quiz` find a section, ends with a question and writes no attempt (any attempts a run
  creates are deleted). Chat runs on the Codex subscription ($0; tokens reported); cost is query embeddings.

Baseline:

| Date | Kind | n | Accuracy | Mean / p95 time | Cost | Fails |
|------|------|---|----------|-----------------|------|-------|
| 2026-12-15 | retrieval, all | 20 | hit@1 0.70, hit@6 0.95, MRR 0.80 | 0.25 s / 0.31 s | $0.000006 (303 tokens) | r06 (paraphrase) |
| | retrieval, term | 7 | hit@1 1.00, hit@6 1.00, MRR 1.00 | 0.28 s / 0.49 s | | |
| | retrieval, paraphrase | 8 | hit@1 0.38, hit@6 0.88, MRR 0.58 | 0.24 s / 0.29 s | | |
| | retrieval, scoped | 3 | hit@1 0.67, hit@6 1.00, MRR 0.75 | 0.23 s / 0.26 s | | |
| | retrieval, cross | 2 | hit@1 1.00, hit@6 1.00, MRR 1.00 | 0.23 s / 0.24 s | | |
| 2026-12-15 | answer, all | 6 | 5/6 | 6.9 s / 10.7 s | $0.000001 embeddings; chat 25.8k in / 1.5k out tokens, Codex $0 | a06 (quiz) |
| | answer, cite | 3 | 3/3 | 8.0 s / 10.7 s | | |
| | answer, not_covered | 2 | 2/2 | 7.3 s / 8.3 s | | |
| | answer, quiz | 1 | 0/1 | 2.9 s / 2.9 s | | |

a06 fails because the model passes the scope as "chapter 6", which `start_quiz` matches to no section.

## Your data stays local

The Postgres volume (`book-study_pgdata`) holds the book's text and your quiz history. Nothing derived from the book
goes in git: tests use invented text, and `agents/book_study/data/` is gitignored for any local files.
