"""The study agent: answers from one project's sources with citations, quizzes one question at a time and records
grades."""

import random
import re
import uuid
from dataclasses import dataclass
from functools import cache
from typing import Literal

import psycopg
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import ModelMessage, ModelRequest, SystemPromptPart, UserPromptPart

from agents.tutor import ingest
from agents.tutor.db import CHAT_MODEL, Hit, pick_section, record_attempt, search
from agents.tutor.ingest import SEP

QUIZ_PASSAGES = 6
RECENT_QUESTIONS = 3
KEEP_MESSAGES = 30

INSTRUCTIONS = """\
You are a study partner for one project's sources (books and web pages). The user has access to them; they are \
copyrighted, so explain in your own words and quote them only in short phrases.

Answering questions:
- Answer only from passages returned by search_sources, and cite every claim with the bracket label exactly as \
given ([Source › section, p. N] or [Source › section](url)).
- Name which source each claim comes from. When sources disagree, say so and cite each side.
- If the passages don't cover it, say "The project doesn't cover this" before anything else, and label any outside \
knowledge as outside knowledge.

Quizzing (when the user asks to be quizzed, optionally on a source, chapter or section):
- Call start_quiz with the scope, then ask exactly one question written from its passages.
- Questions test understanding (explain, why, compare, when to use), never trivia.
- One question at a time. After the user answers, grade it 0 (missed), 1 (partial) or 2 (got it); say what was right \
and what was missed, with a citation; then call record_grade with the Source and Section start_quiz printed.
- The user can ask follow-up questions mid-quiz; answer them, and when they say "next", call start_quiz again \
with the same scope.
"""


@dataclass
class Deps:
    conn: psycopg.Connection
    rng: random.Random
    project_id: uuid.UUID
    user_id: uuid.UUID
    chat_id: uuid.UUID | None = None


def _format(hit: Hit) -> str:
    """PDF: [Source › node path, p. N]; web: [Source › node path](url)."""
    label = f"{hit.source}{SEP}{hit.node_path}"
    if hit.url:
        return f"[{label}]({hit.url})\n{hit.text}"
    if hit.page_start is None:
        return f"[{label}]\n{hit.text}"
    pages = f"pp. {hit.page_start}–{hit.page_end}" if hit.page_end > hit.page_start else f"p. {hit.page_start}"
    return f"[{label}, {pages}]\n{hit.text}"


def _resolve_chapter(chapters: list[str], name: str) -> list[str]:
    """Exact match, else whole-word prefix ("1" -> "1. X", not "10. Y"), else substring matches."""
    s = name.lower()
    word_prefix = re.compile(re.escape(s) + r"(?!\w)")
    return ([c for c in chapters if c.lower() == s] or [c for c in chapters if word_prefix.match(c.lower())]
            or [c for c in chapters if s in c.lower()])


def _chapters(conn: psycopg.Connection, project_id: uuid.UUID, source_id: uuid.UUID | None = None) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT DISTINCT chapter FROM chunks c JOIN sources s ON s.id = c.source_id "
        "WHERE s.project_id = %s AND (%s::uuid IS NULL OR c.source_id = %s) ORDER BY 1",
        (project_id, source_id, source_id))]


def _sources(conn: psycopg.Connection, project_id: uuid.UUID) -> dict[str, uuid.UUID]:
    return dict(conn.execute("SELECT name, id FROM sources WHERE project_id = %s ORDER BY name", (project_id,)))


async def search_sources(ctx: RunContext[Deps], query: str, source: str | None = None,
                         chapter: str | None = None) -> str:
    """Search the project's sources for passages about `query`, optionally only one source and one chapter."""
    conn, pid = ctx.deps.conn, ctx.deps.project_id
    sid = None
    if source:
        sources = _sources(conn, pid)
        sid = next((i for name, i in sources.items() if name.lower() == source.lower()), None)
        if sid is None:
            return f"No source named {source!r}. Choose one of:\n" + "\n".join(sources)
    prefix = None
    if chapter:
        chapters = _chapters(conn, pid, sid)
        matches = _resolve_chapter(chapters, chapter)
        if len(matches) != 1:
            listed = "\n".join(matches or chapters)
            return f"Chapter {chapter!r} matches {'several' if matches else 'no'} chapters. Choose one of:\n{listed}"
        prefix = f"{matches[0]}{SEP.rstrip()}"  # "1. X ›" so "1." can't match "10."
    hits = search(conn, pid, query, await ingest.embed_query(query), source_id=sid, section_prefix=prefix)
    if not hits:
        return "No passages found."
    return "\n\n".join(_format(h) for h in hits)


def _quiz_scope(conn: psycopg.Connection, project_id: uuid.UUID, scope: str | None) -> tuple[str | None, str | None]:
    """pick_section's (scope, chapter): a source name becomes scope "source ›"; a scope naming exactly one chapter
    becomes that chapter, matched as a whole path segment so "1. X" can't match "11. X"; else the scope as given."""
    if not scope:
        return None, None
    if scope.lower() in {s.lower() for s in _sources(conn, project_id)}:
        return f"{scope}{SEP.rstrip()}", None
    if len(matches := _resolve_chapter(_chapters(conn, project_id), scope)) == 1:
        return None, matches[0]
    return scope, None


def start_quiz(ctx: RunContext[Deps], scope: str | None = None) -> str:
    """Pick the next section to quiz (weak and unseen first), within `scope` (a source, chapter or section) if given,
    and return its passages."""
    conn, pid = ctx.deps.conn, ctx.deps.project_id
    section_scope, chapter = _quiz_scope(conn, pid, scope)
    section = pick_section(conn, pid, ctx.deps.user_id, section_scope, ctx.deps.rng, chapter=chapter)
    if section is None:
        return f"no section matches {scope}"
    key = (section.source_id, section.section_key)
    rows = conn.execute(
        "SELECT node_path, section_path, page_start, page_end, text, url FROM chunks "
        "WHERE source_id = %s AND section_key = %s ORDER BY ord",
        key,
    ).fetchall()
    hits = [Hit(node_path, path, start, end, text, section.source, url) for node_path, path, start, end, text, url in rows]
    # Rows come in ingest (reading) order; a sorted sample keeps that order while varying passages across quizzes.
    picked = sorted(ctx.deps.rng.sample(range(len(hits)), min(QUIZ_PASSAGES, len(hits))))
    out = (f"Source: {section.source}\nSection: {section.section_path}\n\n"
           + "\n\n".join(_format(hits[i]) for i in picked))
    recent = conn.execute(
        "SELECT question FROM attempts WHERE user_id = %s AND source_id = %s AND section_key = %s "
        "ORDER BY asked_at DESC LIMIT %s",
        (ctx.deps.user_id, *key, RECENT_QUESTIONS),
    ).fetchall()
    if recent:
        out += "\n\nRecently asked (don't repeat):\n" + "\n".join(f"- {q}" for (q,) in recent)
    return out


def record_grade(ctx: RunContext[Deps], source: str, section: str, question: str, user_answer: str,
                 score: Literal[0, 1, 2], feedback: str) -> str:
    """Save the grade for the user's answer; `source` and `section` are exactly the Source and Section start_quiz
    printed."""
    conn = ctx.deps.conn
    # ponytail: two pages with the same title in one source share a section path; LIMIT 1 picks one of them.
    row = conn.execute(
        "SELECT c.source_id, c.section_key FROM chunks c JOIN sources s ON s.id = c.source_id "
        "WHERE s.project_id = %s AND lower(s.name) = lower(%s) AND c.section_path = %s ORDER BY c.ord LIMIT 1",
        (ctx.deps.project_id, source, section),
    ).fetchone()
    if row is None:
        raise ModelRetry(f"Unknown section {section!r} in source {source!r}: use the exact Source and Section "
                         "start_quiz printed.")
    record_attempt(conn, ctx.deps.user_id, ctx.deps.chat_id, *row, section, question, user_answer, score, feedback)
    return "Recorded."


def keep_recent(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The last KEEP_MESSAGES messages, starting at a user turn so no tool return is cut from its call."""
    for i in range(max(len(messages) - KEEP_MESSAGES, 0), len(messages)):
        m = messages[i]
        if isinstance(m, ModelRequest) and all(isinstance(p, (UserPromptPart, SystemPromptPart)) for p in m.parts):
            return messages[i:]
    return messages  # no safe cut inside the window: keep everything



def turn_failed(e: Exception) -> str:
    """One line about a failed turn; the history stays as it was, so the user can just ask again."""
    detail = str(e).strip().splitlines()[0] if str(e).strip() else ""
    return f"That turn failed ({type(e).__name__}: {detail}); ask again."

# Built lazily so importing this module never touches credentials or the network.
@cache
def study_agent() -> Agent[Deps, str]:
    return Agent(
        CHAT_MODEL,
        deps_type=Deps,
        instructions=INSTRUCTIONS,
        tools=[search_sources, start_quiz, record_grade],
        capabilities=[ProcessHistory(keep_recent)],
        defer_model_check=True,
    )
