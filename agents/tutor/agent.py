"""The study agent: answers from one project's sources with citations, quizzes one question at a time and records
grades."""

import asyncio
import random
import re
import uuid
from dataclasses import dataclass
from functools import cache
from typing import Literal

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import ModelMessage, ModelRequest, SystemPromptPart, UserPromptPart

from agents.tutor import ingest
from agents.tutor.db import CHAT_MODEL, choose_section
from agents.tutor.store import Catalog, Hit, Store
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
    store: Store  # store.local(conn), or store.rest(...) on the deployed server: the same functions either way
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


async def search_sources(ctx: RunContext[Deps], query: str, source: str | None = None,
                         chapter: str | None = None) -> str:
    """Search the project's sources for passages about `query`, optionally only one source and one chapter."""
    store, pid = ctx.deps.store, ctx.deps.project_id
    sid = None
    # Off the event loop: a store call blocks (up to the REST timeout) and would stall every other turn.
    catalog = await asyncio.to_thread(store.catalog, pid) if source or chapter else None
    if source:
        sources = catalog.sources
        sid = next((i for name, i in sources.items() if name.lower() == source.lower()), None)
        if sid is None:
            return f"No source named {source!r}. Choose one of:\n" + "\n".join(sources)
    prefix = None
    if chapter:
        chapters = catalog.chapters(sid)
        matches = _resolve_chapter(chapters, chapter)
        if len(matches) != 1:
            listed = "\n".join(matches or chapters)
            return f"Chapter {chapter!r} matches {'several' if matches else 'no'} chapters. Choose one of:\n{listed}"
        prefix = f"{matches[0]}{SEP.rstrip()}"  # "1. X ›" so "1." can't match "10."
    vec = await ingest.embed_query(query)
    hits = await asyncio.to_thread(store.search, pid, query, vec, source_id=sid, section_prefix=prefix)
    if not hits:
        return "No passages found."
    return "\n\n".join(_format(h) for h in hits)


def _quiz_scope(store: Store, project_id: uuid.UUID, scope: str | None) -> tuple[str | None, str | None]:
    """pick_section's (scope, chapter): a source name becomes scope "source ›"; a scope naming exactly one chapter
    becomes that chapter, matched as a whole path segment so "1. X" can't match "11. X"; else the scope as given."""
    if not scope:
        return None, None
    catalog: Catalog = store.catalog(project_id)
    if scope.lower() in {s.lower() for s in catalog.sources}:
        return f"{scope}{SEP.rstrip()}", None
    if len(matches := _resolve_chapter(catalog.chapters(), scope)) == 1:
        return None, matches[0]
    return scope, None


def start_quiz(ctx: RunContext[Deps], scope: str | None = None) -> str:
    """Pick the next section to quiz (weak and unseen first), within `scope` (a source, chapter or section) if given,
    and return its passages."""
    store, pid = ctx.deps.store, ctx.deps.project_id
    section_scope, chapter = _quiz_scope(store, pid, scope)
    section = choose_section(store.mastery(pid, ctx.deps.user_id), section_scope, ctx.deps.rng, chapter=chapter)
    if section is None:
        return f"no section matches {scope}"
    rows, recent = store.quiz_material(section.source_id, section.section_key, ctx.deps.user_id, RECENT_QUESTIONS)
    hits = [Hit(node_path, path, start, end, text, section.source, url) for node_path, path, start, end, text, url in rows]
    # Rows come in ingest (reading) order; a sorted sample keeps that order while varying passages across quizzes.
    picked = sorted(ctx.deps.rng.sample(range(len(hits)), min(QUIZ_PASSAGES, len(hits))))
    out = (f"Source: {section.source}\nSection: {section.section_path}\n\n"
           + "\n\n".join(_format(hits[i]) for i in picked))
    if recent:
        out += "\n\nRecently asked (don't repeat):\n" + "\n".join(f"- {q}" for q in recent)
    return out


def record_grade(ctx: RunContext[Deps], source: str, section: str, question: str, user_answer: str,
                 score: Literal[0, 1, 2], feedback: str) -> str:
    """Save the grade for the user's answer; `source` and `section` are exactly the Source and Section start_quiz
    printed."""
    store = ctx.deps.store
    row = store.section_ref(ctx.deps.project_id, source, section)
    if row is None:
        raise ModelRetry(f"Unknown section {section!r} in source {source!r}: use the exact Source and Section "
                         "start_quiz printed.")
    store.record_attempt(ctx.deps.user_id, ctx.deps.chat_id, *row, section, question, user_answer, score, feedback)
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
