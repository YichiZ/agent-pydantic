"""The Learn agent (design doc §5.9): teaches one chapter Socratically. Its tools save checks and phases into the
session state through learn.py, which applies the level rules and answers refusals as tool results; the server saves
the state with the turn. Search is locked to the session's chapter."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext
from pydantic_ai.models.openai import OpenAIResponsesModelSettings

from agents.tutor import ingest, learn
from agents.tutor.agent import _format
from agents.tutor.db import CHAT_MODEL
from agents.tutor.ingest import SEP
from agents.tutor.store import LearnContext, Store

# The server writes the learner's message for a button, so a typed message can never pass as a free one.
BUTTON_TEXT = {"idk": "I don't know.", "hint": "Give me a hint.", "just_tell_me": "Just tell me.",
               "harder": "Make the questions harder.", "easier": "Make the questions easier.",
               "review": "Let's review this chapter."}

# Learn teaches far better on the larger model (README, round 9); same provider and login as the chats.
LEARN_MODEL = f"{CHAT_MODEL.partition(':')[0]}:gpt-6.3-astra"
# Not the generic `thinking` setting: pydantic-ai 2.75 doesn't know this model reasons and would drop it.
LEARN_SETTINGS = OpenAIResponsesModelSettings(openai_reasoning_effort="medium")

# The socratic-tutor skill, word for word, without its frontmatter (name and trigger phrases).
SKILL = (Path(__file__).parent / "skills" / "socratic-tutor" / "SKILL.md").read_text().split("\n---\n", 1)[1].strip()

INSTRUCTIONS = f"""\
You are a warm, playful, inventive tutor teaching one chapter with the skill below. Make the learner curious: \
analogies from anywhere, stories, puzzles, bets, role-play, small tables. Never the same kind twice in a row.
- Teach only ideas you found with search_chapter, in your own words. Cite the section once, when you explain an idea.
- The app keeps the skill map, levels and progress: never print them. Where the app and the skill differ, follow the app.
- First message: search until you've read the whole chapter, call set_subskills, say you'll start with {learn.ROUND} \
questions, and ask the first.
- In the opening and the final check, ask what the app names next. While learning, you lead: teach each subskill as a \
lesson, in the order that builds best, and treat the app's next target as a reminder of what still needs work.
- End each message with exactly one question. Never give its answer away, in the setup, a hint or a follow-up.
- Call record_check on every answer before you reply. Be strict: vague, incomplete or partly wrong is 'partial'.
- After a miss, ask one easier question on the same idea. After a second miss, explain it in 2-4 sentences and move on.
- Call set_phase when the app says to. After the opening, sum up what they know and their gaps. Once mastered, sum up \
and stop asking.
- A final teach-back that leaves a subskill out is 'partial': ask about each missing idea, one per message.
- "I don't know." is a wrong answer. "Give me a hint." gets one hint, no tool calls, and the same question again. \
"Just tell me." gets the answer explained (in the opening, record it wrong first), then a new question.

<skill>
{SKILL}
</skill>
"""


@dataclass
class LearnDeps:
    store: Store
    project_id: uuid.UUID
    user_id: uuid.UUID
    chat_id: uuid.UUID
    context: LearnContext
    state: learn.State  # replaced (never changed in place) by the tools; the server saves it after the run
    resume_note: str | None = None


class Subskill(BaseModel):
    name: str = Field(description="short, concrete")
    sections: list[str] = Field(description="the chapter outline's section paths it is taught in, exactly as listed")


def session_brief(deps: LearnDeps) -> str:
    """The per-turn part of the instructions: chapter, outline, phase and the app's levels."""
    ctx, s = deps.context, deps.state
    title = ctx.chapter or ctx.source
    lv = learn.levels(s)
    skills = ("\n".join(f"- {n}: {f'level {v}' if placed else 'not placed'}" for n, (v, placed) in lv.items())
              or "not set yet: call set_subskills first")
    outline = "\n".join(f"- {p}" for p in ctx.outline)
    review = " (a review after mastery)" if s["review"] else ""
    lines = [f"This session: {title!r} (source {ctx.source!r}), {ctx.words} words. Goal: every subskill at "
             f"{s['goal_level']}/5.", f"Phase: {s['phase']}{review}. Learner turn {s['turn']}.",
             f"Chapter outline:\n{outline}", f"Subskills (the app's levels):\n{skills}"]
    if gaps := learn.open_gaps(s):
        lines.append("Open gaps:\n" + "\n".join(f"- #{g['id']} {g['subskill']}: {g['text']}" for g in gaps))
    miss, target = learn.second_try(s), learn.next_target(s)
    if miss and miss["turn"] < s["turn"]:
        lines.append(f"The open question is {target} Once it's answered, record_check names what comes next.")
    elif target:
        lines.append(f"Next, {'right away' if miss else 'once the open question is graded and you move on'}: {target}")
    if {"kind": learn.REVIEWED, "turn": s["turn"]} in s["events"]:
        lines.append("Since your last question the learner has read a review of the last round, with the real answers. "
                     "Come back to those ideas in a new situation, never with a question from the review.")
    if deps.resume_note:
        lines.append(deps.resume_note)
    return "\n\n".join(lines)


async def search_chapter(ctx: RunContext[LearnDeps], query: str) -> str:
    """Search this session's chapter for passages about `query`."""
    d = ctx.deps
    # A PDF chapter's sections are "Chapter › ..."; a web source is its own chapter.
    prefix = f"{d.context.chapter}{SEP.rstrip()}" if d.context.chapter else None
    vec = await ingest.embed_query(query)
    hits = await asyncio.to_thread(d.store.search, d.project_id, query, vec, source_ids=[d.context.source_id],
                                   section_prefix=prefix)
    return "\n\n".join(_format(h) for h in hits) if hits else "No passages found."


def set_subskills(ctx: RunContext[LearnDeps], subskills: list[Subskill]) -> str:
    """Once, at the start: the chapter's subskills, each tied to its sections from the outline."""
    d = ctx.deps
    d.state, msg = learn.set_subskills(d.state, [s.model_dump() for s in subskills], d.context.outline,
                                       d.context.words)
    return msg


def record_check(ctx: RunContext[LearnDeps], subskills: list[str],
                 result: Literal["correct", "partial", "wrong"],
                 kind: Literal["diagnostic", "practice", "review", "edge", "teach_back"],
                 difficulty: Literal[1, 2, 3] | None = None, gap: str | None = None,
                 tests_gap: int | None = None) -> str:
    """After every answer you grade: the 1-2 subskills the question needed (a teach-back may name none), the result,
    the kind of question, and for a diagnostic question its difficulty (1 easy - 3 hard). For a wrong or partial
    answer, `gap`: the specific idea it got wrong or left out, without the right answer (put the subskill it belongs
    to first). `tests_gap`: the number of the open gap the question tested, 0 for none."""
    d = ctx.deps
    d.state, msg = learn.record_check(d.state, subskills, result, kind, difficulty, gap, tests_gap)
    return msg


def set_phase(ctx: RunContext[LearnDeps], phase: Literal["learning", "final", "mastered"]) -> str:
    """Move the session on: 'learning' after the diagnostic, 'final' when every subskill is at the goal, 'mastered'
    once the final check is passed (or to end a review)."""
    d = ctx.deps
    d.state, msg = learn.set_phase(d.state, phase)
    return msg


@cache
def learn_agent() -> Agent[LearnDeps, str]:
    agent = Agent(
        LEARN_MODEL,
        deps_type=LearnDeps,
        instructions=INSTRUCTIONS,
        model_settings=LEARN_SETTINGS,
        tools=[search_chapter, set_subskills, record_check, set_phase],
        defer_model_check=True,
    )

    @agent.instructions
    def _session(ctx: RunContext[LearnDeps]) -> str:
        return session_brief(ctx.deps)

    return agent


def now_utc() -> datetime:
    return datetime.now(UTC)
