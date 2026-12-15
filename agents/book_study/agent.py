"""The study agent: answers from the book with citations, quizzes one question at a time and records grades."""

import random
from dataclasses import dataclass
from functools import cache
from typing import Literal

import psycopg
from pydantic_ai import Agent, ModelRetry, RunContext

from agents.book_study import config, models
from agents.book_study.mastery import pick_section, record_attempt
from agents.book_study.outline import SEP
from agents.book_study.search import search

QUIZ_PASSAGES = 6

INSTRUCTIONS = """\
You are a study partner for one book. The user owns their copy; it is copyrighted, so explain in your own words and \
quote the book only in short phrases.

Answering questions:
- Answer only from passages returned by search_book, and cite [section path, p. N] for each claim.
- If the passages don't cover it, say "The book doesn't cover this" before anything else, and label any outside \
knowledge as outside knowledge.

Quizzing (when the user asks to be quizzed, optionally on a chapter or section):
- Call start_quiz with the scope, then ask exactly one question written from its passages.
- Questions test understanding (explain, why, compare, when to use), never trivia.
- One question at a time. After the user answers, grade it 0 (missed), 1 (partial) or 2 (got it); say what was right \
and what was missed, with a citation; then call record_grade.
- The user can ask follow-up questions mid-quiz; answer them, and when they say "next", call start_quiz again \
with the same scope.
"""


@dataclass
class Deps:
    conn: psycopg.Connection
    rng: random.Random


def _format(node_path: str, page_start: int, page_end: int, text: str) -> str:
    pages = f"pp. {page_start}–{page_end}" if page_end > page_start else f"p. {page_start}"
    return f"[{node_path}, {pages}]\n{text}"


def _resolve_chapter(chapters: list[str], name: str) -> list[str]:
    """Exact match, else case-insensitive prefix matches, else substring matches."""
    s = name.lower()
    return ([c for c in chapters if c.lower() == s] or [c for c in chapters if c.lower().startswith(s)]
            or [c for c in chapters if s in c.lower()])


async def search_book(ctx: RunContext[Deps], query: str, chapter: str | None = None) -> str:
    """Search the book for passages about `query`, optionally only within one chapter."""
    prefix = None
    if chapter:
        chapters = [r[0] for r in ctx.deps.conn.execute("SELECT DISTINCT chapter FROM chunks ORDER BY 1")]
        matches = _resolve_chapter(chapters, chapter)
        if len(matches) != 1:
            listed = "\n".join(matches or chapters)
            return f"Chapter {chapter!r} matches {'several' if matches else 'no'} chapters. Choose one of:\n{listed}"
        prefix = f"{matches[0]}{SEP.rstrip()}"  # "1. X ›" so "1." can't match "10."
    hits = search(ctx.deps.conn, query, await models.embed_query(query), section_prefix=prefix)
    if not hits:
        return "No passages found."
    return "\n\n".join(_format(h.node_path, h.page_start, h.page_end, h.text) for h in hits)


def start_quiz(ctx: RunContext[Deps], scope: str | None = None) -> str:
    """Pick the next section to quiz (weak and unseen first), within `scope` if given, and return its passages."""
    section = pick_section(ctx.deps.conn, scope, ctx.deps.rng)
    if section is None:
        return f"no section matches {scope}"
    rows = ctx.deps.conn.execute(
        "SELECT node_path, page_start, page_end, text FROM chunks WHERE section_path = %s ORDER BY ord, id LIMIT %s",
        (section, QUIZ_PASSAGES),
    ).fetchall()
    return f"Section: {section}\n\n" + "\n\n".join(_format(*row) for row in rows)


def record_grade(ctx: RunContext[Deps], section_path: str, question: str, user_answer: str,
                 score: Literal[0, 1, 2], feedback: str) -> str:
    """Save the grade for the user's answer; `section_path` is the one start_quiz returned."""
    if ctx.deps.conn.execute("SELECT 1 FROM chunks WHERE section_path = %s LIMIT 1", (section_path,)).fetchone() is None:
        raise ModelRetry(f"Unknown section {section_path!r}: use the exact section path start_quiz returned.")
    record_attempt(ctx.deps.conn, section_path, question, user_answer, score, feedback)
    return "Recorded."


# Built lazily so importing this module never touches credentials or the network.
@cache
def study_agent() -> Agent[Deps, str]:
    return Agent(
        config.CHAT_MODEL,
        deps_type=Deps,
        instructions=INSTRUCTIONS,
        tools=[search_book, start_quiz, record_grade],
        defer_model_check=True,
    )
