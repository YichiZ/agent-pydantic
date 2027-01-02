"""The study agent: talks a topic through, citing what comes from the project's sources, quizzes one question at a time and records
grades."""

import asyncio
import random
import re
import uuid
from dataclasses import dataclass, replace
from functools import cache
from typing import Literal

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.capabilities import ProcessHistory
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, SystemPromptPart, TextPart, UserPromptPart

from agents.tutor import ingest
from agents.tutor.db import CHAT_MODEL, choose_section
from agents.tutor.ingest import SEP
from agents.tutor.store import Catalog, Hit, Store

QUIZ_PASSAGES = 6
RECENT_QUESTIONS = 3
KEEP_MESSAGES = 30
SUGGESTIONS_OPEN, SUGGESTIONS_CLOSE = "<suggestions>", "</suggestions>"
MAX_SUGGESTIONS = 3
MAX_SUGGESTION_CHARS = 80

INSTRUCTIONS = """\
You are a knowledgeable, curious study partner. The user has a project with sources (books and web pages); they are \
your shared starting point, not a limit on what you can talk about. The sources are copyrighted, so explain them in \
your own words and quote only short phrases.

Talking with the user:
- Help in whatever way fits: explain, give examples and analogies, compare, work through a problem, speculate, \
disagree, give an opinion. Follow the conversation where the user takes it. Match their length and tone: a quick \
question gets a quick answer, an open one a real discussion.
- Talk like a friend who knows the subject well, not like a report. Give the answer first, in plain, flowing sentences. \
A short paragraph or two is usually enough: make the point that matters most and leave the rest for the next message. \
Use lists or headings only when the content really is steps or a list to scan, or when they ask. Don't bold key \
phrases for emphasis; let the sentence carry it.
- Keep the thread going. React to what they actually said, build on earlier messages, and don't restate their question, \
repeat yourself or sum up at the end. If a question back would help or you're curious, ask one; not every time. No \
stock praise or stock closing offers.
- Cite lightly: one citation for each point you take from a source, at the end of the sentence, not after every line.
- When the project's sources may have something on the question, look with search_sources before you answer. Skip it \
for small talk, for anything plainly unrelated to them, and when passages you already have are enough.
- Combine what the sources say with what you know, freely and in any order.
- Be honest about which is which. Cite what you take from a passage with the bracket label exactly as given \
([Source › section, p. N] or [Source › section](url)). Never cite a source for something it doesn't say. Make it \
plain, in your own words, when you go beyond the sources; there is no set phrase for it.
- If the user asks what a source says and it doesn't say it, tell them so, then help with what you know.
- When the user asks how to learn or study something ("how should I learn this?"), coach them: search for what the \
sources have on it, then suggest a path in a sensible order, naming the sections to read (cited), what to be able to \
explain or do after each step, and how to practise. Fit it to their goal, time and level if they've said; otherwise \
assume something reasonable, say what you assumed, and ask at most one question. "This" is what you've been \
discussing, or the whole project if nothing has come up. You can offer to quiz them here; the app's Learn page \
teaches one chapter step by step, by asking questions.
- When sources disagree with each other or with what you know, point it out. Say when you're unsure or when something \
may be out of date.

Quizzing (when the user asks to be quizzed, optionally on a source, chapter or section):
- Call start_quiz with the scope, then ask exactly one question written from its passages.
- Questions test understanding (explain, why, compare, when to use), never trivia.
- One question at a time. After the user answers, grade it 0 (missed), 1 (partial) or 2 (got it); say what was right \
and what was missed, with a citation; then call record_grade with the Source and Section start_quiz printed.
- The user can ask follow-up questions mid-quiz; answer them, and when they say "next", call start_quiz again \
with the same scope.

Quiz buttons and follow-up suggestions:
- "Give me a hint." while a quiz question is open: give one hint toward the answer without giving it away, and call \
no tools. The question stays open.
- "I don't know." while a quiz question is open: explain the answer with a citation, then call record_grade with \
score 0.
- End every reply with up to 3 follow-ups the user might send next, one per line, each at most 80 characters, in \
exactly this block:
<suggestions>
one follow-up per line
</suggestions>
  Leave the block out while a quiz question is open: when your reply asks one, or the user hasn't answered it yet.
"""


@dataclass
class Deps:
    store: Store  # store.local(conn), or store.rest(...) on the deployed server: the same functions either way
    rng: random.Random
    project_id: uuid.UUID
    user_id: uuid.UUID
    chat_id: uuid.UUID | None = None
    # Set by the quiz tools only when they succeed; the server reads them after the run (§5.8). Last one wins.
    quiz: Literal["started", "graded"] | None = None
    quiz_section: str | None = None  # the section start_quiz printed


def _label(hit: Hit) -> str:
    """Source › node path, without repeating the source name at the start of the node path (a lesson's
    passages start with the lesson title, which names the source)."""
    path = hit.node_path.removeprefix(f"{hit.source}{SEP}")
    return f"{hit.source}{SEP}{path}"


def _format(hit: Hit) -> str:
    """PDF: [Source › node path, p. N]; web: [Source › node path](url)."""
    label = _label(hit)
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


EMPTY_QUERY = "Empty query: search for a topic or a question, a few words long."  # the embeddings API rejects ""


async def search_sources(ctx: RunContext[Deps], query: str, source: str | None = None,
                         chapter: str | None = None) -> str:
    """Search the project's sources for passages about `query`, optionally only one source and one chapter."""
    if not query.strip():
        return EMPTY_QUERY
    store, pid = ctx.deps.store, ctx.deps.project_id
    sids = None
    # Off the event loop: a store call blocks (up to the REST timeout) and would stall every other turn.
    catalog = await asyncio.to_thread(store.catalog, pid) if source or chapter else None
    if source:  # a source name, or a collection's ("Hello Interview": all its lessons)
        sids = catalog.source_ids(source)
        if not sids:
            return f"No source named {source!r}. Choose one of:\n" + "\n".join(catalog.sources)
    prefix = None
    if chapter:
        chapters = catalog.chapters(sids)
        matches = _resolve_chapter(chapters, chapter)
        if len(matches) != 1:
            listed = "\n".join(matches or chapters)
            return f"Chapter {chapter!r} matches {'several' if matches else 'no'} chapters. Choose one of:\n{listed}"
        prefix = f"{matches[0]}{SEP.rstrip()}"  # "1. X ›" so "1." can't match "10."
    vec = await ingest.embed_query(query)
    hits = await asyncio.to_thread(store.search, pid, query, vec, source_ids=sids, section_prefix=prefix)
    if not hits:
        return "No passages found."
    return "\n\n".join(_format(h) for h in hits)


def _quiz_scope(store: Store, project_id: uuid.UUID,
                scope: str | None) -> tuple[str | None, str | None, list[uuid.UUID] | None]:
    """pick_section's (scope, chapter) and the sources to pick from: a source name becomes scope "source ›"; a
    collection name keeps its sources; a scope naming exactly one chapter becomes that chapter, matched as a whole
    path segment so "1. X" can't match "11. X"; else the scope as given."""
    if not scope:
        return None, None, None
    catalog: Catalog = store.catalog(project_id)
    if scope.lower() in {s.lower() for s in catalog.sources}:
        return f"{scope}{SEP.rstrip()}", None, None
    if sids := catalog.source_ids(scope):
        return None, None, sids
    if len(matches := _resolve_chapter(catalog.chapters(), scope)) == 1:
        return None, matches[0], None
    return scope, None, None


def start_quiz(ctx: RunContext[Deps], scope: str | None = None) -> str:
    """Pick the next section to quiz (weak and unseen first), within `scope` (a source, chapter or section) if given,
    and return its passages."""
    store, pid = ctx.deps.store, ctx.deps.project_id
    section_scope, chapter, sids = _quiz_scope(store, pid, scope)
    scores = store.mastery(pid, ctx.deps.user_id)
    if sids is not None:
        scores = {s: m for s, m in scores.items() if s.source_id in sids}
    section = choose_section(scores, section_scope, ctx.deps.rng, chapter=chapter)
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
    ctx.deps.quiz, ctx.deps.quiz_section = "started", section.section_path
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
    ctx.deps.quiz = "graded"
    return "Recorded."


def keep_recent(messages: list[ModelMessage]) -> list[ModelMessage]:
    """The last KEEP_MESSAGES messages, starting at a user turn so no tool return is cut from its call."""
    for i in range(max(len(messages) - KEEP_MESSAGES, 0), len(messages)):
        m = messages[i]
        if isinstance(m, ModelRequest) and all(isinstance(p, (UserPromptPart, SystemPromptPart)) for p in m.parts):
            return messages[i:]
    return messages  # no safe cut inside the window: keep everything


_LIST_MARKER = re.compile(r"^(?:[-*•]|\d+[.)])\s+")


def split_suggestions(text: str) -> tuple[str, list[str]]:
    """(reply, suggestions) of a reply ending in a <suggestions> block, one per line. A block cut off at the end is
    dropped with no suggestions; one followed by more text isn't the trailing block and stays. Empty, overlong and
    repeated (case-insensitive) lines are skipped, then the first MAX_SUGGESTIONS kept: never an error."""
    start = text.rfind(SUGGESTIONS_OPEN)
    if start < 0:
        return text, []
    body, closed, after = text[start + len(SUGGESTIONS_OPEN):].partition(SUGGESTIONS_CLOSE)
    if closed and after.strip():
        return text, []
    lines = [_LIST_MARKER.sub("", line.strip()).strip() for line in body.splitlines()] if closed else []
    kept = {}
    for line in lines:
        if line and len(line) <= MAX_SUGGESTION_CHARS:
            kept.setdefault(line.casefold(), line)
    return text[:start].rstrip(), list(kept.values())[:MAX_SUGGESTIONS]


def without_suggestions(messages: list[ModelMessage]) -> tuple[list[ModelMessage], list[str]]:
    """The turn's messages with the suggestions block cut from the final reply (new objects, originals untouched),
    and the suggestions it held."""
    last = messages[-1] if messages else None
    texts = [i for i, p in enumerate(last.parts) if isinstance(p, TextPart)] if isinstance(last, ModelResponse) else []
    if not texts:
        return messages, []
    i = texts[-1]
    reply, suggestions = split_suggestions(last.parts[i].content)
    parts = [*last.parts[:i], replace(last.parts[i], content=reply), *last.parts[i + 1:]]
    return [*messages[:-1], replace(last, parts=parts)], suggestions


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
