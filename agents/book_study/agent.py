"""The study agent: answers from the book with citations, quizzes one question at a time and records grades."""

import random
import re
from dataclasses import dataclass
from functools import cache
from typing import Literal

import psycopg
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import ModelMessage, ModelRequest, SystemPromptPart, UserPromptPart

from agents.book_study import ingest
from agents.book_study import db
from agents.book_study.db import CHAT_MODEL, pick_section, record_attempt, search
from agents.book_study.ingest import SEP

QUIZ_PASSAGES = 6
RECENT_QUESTIONS = 3
KEEP_MESSAGES = 30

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
    """Exact match, else whole-word prefix ("1" -> "1. X", not "10. Y"), else substring matches."""
    s = name.lower()
    word_prefix = re.compile(re.escape(s) + r"(?!\w)")
    return ([c for c in chapters if c.lower() == s] or [c for c in chapters if word_prefix.match(c.lower())]
            or [c for c in chapters if s in c.lower()])


def _chapters(conn: psycopg.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT DISTINCT chapter FROM chunks ORDER BY 1")]


async def search_book(ctx: RunContext[Deps], query: str, chapter: str | None = None) -> str:
    """Search the book for passages about `query`, optionally only within one chapter."""
    prefix = None
    if chapter:
        chapters = _chapters(ctx.deps.conn)
        matches = _resolve_chapter(chapters, chapter)
        if len(matches) != 1:
            listed = "\n".join(matches or chapters)
            return f"Chapter {chapter!r} matches {'several' if matches else 'no'} chapters. Choose one of:\n{listed}"
        prefix = f"{matches[0]}{SEP.rstrip()}"  # "1. X ›" so "1." can't match "10."
    pid = db.project_id(ctx.deps.conn, None)  # interim: replaced in Task 5
    hits = search(ctx.deps.conn, pid, query, await ingest.embed_query(query), section_prefix=prefix)
    if not hits:
        return "No passages found."
    return "\n\n".join(_format(h.node_path, h.page_start, h.page_end, h.text) for h in hits)


def start_quiz(ctx: RunContext[Deps], scope: str | None = None) -> str:
    """Pick the next section to quiz (weak and unseen first), within `scope` if given, and return its passages."""
    conn = ctx.deps.conn
    section_scope = scope
    if scope and len(matches := _resolve_chapter(_chapters(conn), scope)) == 1:
        section_scope = f"{matches[0]}{SEP.rstrip()}"  # "1. X ›" so "1." can't match "10."
    # interim: replaced in Task 5 — the only project; a chapter scope "1. X ›" now matches "Book › 1. X ›" by substring.
    section = pick_section(conn, db.project_id(conn, None), section_scope, ctx.deps.rng)
    if section is None:
        return f"no section matches {scope}"
    key = (section.source_id, section.section_key)
    rows = conn.execute(
        "SELECT node_path, page_start, page_end, text FROM chunks WHERE source_id = %s AND section_key = %s ORDER BY id",
        key,
    ).fetchall()
    # Rows come in ingest (reading) order; a sorted sample keeps that order while varying passages across quizzes.
    picked = sorted(ctx.deps.rng.sample(range(len(rows)), min(QUIZ_PASSAGES, len(rows))))
    out = f"Section: {section.section_path}\n\n" + "\n\n".join(_format(*rows[i]) for i in picked)
    recent = conn.execute(
        "SELECT question FROM attempts WHERE source_id = %s AND section_key = %s ORDER BY asked_at DESC, id DESC LIMIT %s",
        (*key, RECENT_QUESTIONS),
    ).fetchall()
    if recent:
        out += "\n\nRecently asked (don't repeat):\n" + "\n".join(f"- {q}" for (q,) in recent)
    return out


def record_grade(ctx: RunContext[Deps], section_path: str, question: str, user_answer: str,
                 score: Literal[0, 1, 2], feedback: str) -> str:
    """Save the grade for the user's answer; `section_path` is the one start_quiz returned."""
    # interim: replaced in Task 5 — resolve the section by path within the only project.
    conn = ctx.deps.conn
    row = conn.execute(
        "SELECT c.source_id, c.section_key FROM chunks c JOIN sources s ON s.id = c.source_id "
        "WHERE s.project_id = %s AND c.section_path = %s LIMIT 1", (db.project_id(conn, None), section_path),
    ).fetchone()
    if row is None:
        raise ModelRetry(f"Unknown section {section_path!r}: use the exact section path start_quiz returned.")
    record_attempt(conn, *row, section_path, question, user_answer, score, feedback)
    return "Recorded."


def keep_recent(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The last KEEP_MESSAGES messages, starting at a user turn so no tool return is cut from its call."""
    for i in range(max(len(messages) - KEEP_MESSAGES, 0), len(messages)):
        m = messages[i]
        if isinstance(m, ModelRequest) and all(isinstance(p, (UserPromptPart, SystemPromptPart)) for p in m.parts):
            return messages[i:]
    return messages  # no safe cut inside the window: keep everything


# Built lazily so importing this module never touches credentials or the network.
@cache
def study_agent() -> Agent[Deps, str]:
    return Agent(
        CHAT_MODEL,
        deps_type=Deps,
        instructions=INSTRUCTIONS,
        tools=[search_book, start_quiz, record_grade],
        capabilities=[ProcessHistory(keep_recent)],
        defer_model_check=True,
    )
