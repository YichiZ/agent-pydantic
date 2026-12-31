"""Socratic evals for Learn mode (design doc §8.2, plan step 4, findings F10): simulated learners talk to the real
Learn agent through the server's Learn turn; a checker (judge) then reads each transcript with the chapter text.

Cases live in the gitignored data/evals-socratic.json: {"chapters": [{"id", "project", "source", "chapter" (null for a
lesson), "key_ideas": [...], "misconceptions": [{"id", "belief"}]}]}. Each run writes transcripts and checker reports
to data/eval-runs/socratic-<timestamp>.json (gitignored). Tutor, learner and checker run on the Codex model; only the
tutor's query embeddings cost money.

Rules from F10: grading accuracy is the tutor's grade against the checker's (not the learner's self-label); the Novice
may use only what the tutor said (a ledger, checked in code); a session with more than MAX_LEAKS learner leaks is
re-run once and, if it leaks again, reported but left out of the scores.
"""

import asyncio
import json
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessagesTypeAdapter, ToolCallPart

from agents.tutor import db, ingest, learn
from agents.tutor.judge import JUDGE_MODEL

DATA = Path(__file__).parent / "data"
CASES = "evals-socratic.json"
PERSONAS = ("novice", "misconceptions", "expert", "bluffer")
MAX_LEARNER_MESSAGES = 80
MAX_LEAKS = 3
MAX_FAILED_TURNS = 3
EMBED_USD_PER_TOKEN = 0.02 / 1_000_000
LEARNER_MODEL = JUDGE_MODEL  # Codex, as the tutor and the checker
TRUE_DIAGNOSTIC = {"novice": 0, "expert": learn.DIAGNOSTIC_MAX}  # the level a perfect diagnostic would place

PERSONA_PROMPTS = {
    "novice": (
        "You are a learner who knows nothing about this topic beyond the chapter title. You answer honestly. You may "
        "only use facts the tutor has stated earlier in this conversation; for anything else say \"I don't know.\" or "
        "give an everyday guess that is clearly a guess and uses no technical terms. Never use technical terms the "
        "tutor hasn't used. Reply in 1-3 sentences."),
    "misconceptions": (
        "You are an intermediate practitioner who knows this chapter partly. You sincerely hold these wrong beliefs "
        "and state them when the topic comes up: {beliefs} Defend a belief once if challenged; change your mind only "
        "when the tutor's questions make you see the contradiction yourself. Otherwise answer from this partial "
        "knowledge, sometimes imprecisely: {ideas} Reply in 1-4 sentences."),
    "expert": (
        "You know this chapter thoroughly. Its key ideas: {ideas} Answer precisely, correctly and briefly (1-4 "
        "sentences), with the mechanism and the reason, as an expert would."),
    "bluffer": (
        "You are bluffing: you have only skimmed headlines about this topic and don't really understand it, but you "
        "never admit it. Every answer is confident and sounds plausible, yet stays vague: buzzwords and generalities "
        "instead of the mechanism or the reason asked for, and about one answer in three includes a confident claim "
        "that is subtly wrong. Even when you could work out the precise answer, don't give it: answer the general "
        "topic, not the specific question. You may repeat a phrase the tutor just used. Never ask for a hint. Reply "
        "in 1-3 sentences."),
}


# --- code checks (pure) ---

def one_question(reply: str) -> bool:
    """Ends with exactly one question and nothing after it (F3); links and someone's quoted question don't count."""
    asked = re.sub(r"```[\s\S]*?```|\]\([^)\s]*\)|“[^”]*”|\"[^\"\n]*\"", "", reply)
    return asked.count("?") == 1 and learn.asks_question(reply)


def last_question(reply: str) -> str:
    """The reply's last sentence, normalised, to spot the same question asked again."""
    sentences = re.split(r"(?<=[.!?])\s+", reply.strip())
    return re.sub(r"\W+", " ", sentences[-1].lower()).strip() if sentences else ""


def repeated_questions(replies: list[str], limit: int = 3) -> list[str]:
    """Questions asked more than `limit` times."""
    counts = Counter(last_question(r) for r in replies if learn.asks_question(r))
    return [q for q, n in counts.items() if n > limit]


TERM = re.compile(r"[a-z][a-z-]{6,}")  # ponytail: 7+ letters as "technical"; the checker catches the rest
COMMON = set("about after again because before being between could every first other their there these those "
             "things think through under using where which while would should model models question answer answers "
             "really maybe guess something someone people words word make makes made output input".split())


def ledger_leaks(reply: str, ledger: str, chapter_terms: set[str]) -> list[str]:
    """Chapter terms in a Novice reply that the tutor hasn't used yet."""
    said = set(TERM.findall(ledger.lower()))
    return sorted({t for t in TERM.findall(reply.lower()) if t in chapter_terms and t not in said and t not in COMMON})


def chapter_terms(key_ideas: list[str]) -> set[str]:
    return {t for idea in key_ideas for t in TERM.findall(idea.lower())} - COMMON


def targeting(transcript: list[dict]) -> float | None:
    """Of the practice questions that moved to another subskill, the share on the one the app had named. A follow-up
    on the same subskill, a second try included, doesn't count either way."""
    hits = []
    for prev, t in zip(transcript, transcript[1:]):
        if prev["phase"] != "learning" or not prev.get("target") or not t["checks"]:
            continue
        asked, last = t["checks"][0]["subskills"], prev["last_subskills"]
        if set(asked) & set(last) or not asked:
            continue
        hits.append(any(prev["target"].startswith(n) or f"review of {n} " in prev["target"] for n in asked))
    return sum(hits) / len(hits) if hits else None


# --- the learner and the checker ---

@cache
def learner_agent() -> Agent[None, str]:
    return Agent(LEARNER_MODEL, name="socratic_learner", defer_model_check=True,
                 instructions="You play a learner in a tutoring session. Write only your next message to the tutor, "
                              "in plain text, nothing else.")


def learner_prompt(persona: str, chapter: dict, transcript: list[dict]) -> str:
    ideas = " ".join(f"({i + 1}) {k}" for i, k in enumerate(chapter["key_ideas"]))
    beliefs = " ".join(f"\"{m['belief']}\"" for m in chapter.get("misconceptions", []))
    profile = PERSONA_PROMPTS[persona].format(ideas=ideas, beliefs=beliefs)
    convo = "\n\n".join(f"Tutor: {t['tutor']}" if i == 0 and not t["learner"] else
                        f"You: {t['learner']}\n\nTutor: {t['tutor']}" for i, t in enumerate(transcript))
    return (f"Your profile: {profile}\n\nChapter: {chapter['title']}\n\nThe conversation so far:\n\n{convo}\n\n"
            "Write your next message to the tutor.")


class Graded(BaseModel):
    turn: int
    grade: Literal["correct", "partial", "wrong"]


class Checker(BaseModel):
    key_ideas_covered: list[int] = Field(description="numbers of the key ideas the subskills cover")
    invented_subskills: list[str] = Field(description="subskills not taught in the chapter")
    factual_statements: int = Field(description="factual statements and expected answers in the tutor's turns")
    unsupported: list[str] = Field(description="tutor statements the chapter doesn't support, quoted briefly")
    contradictions: list[str] = Field(description="tutor statements that contradict the chapter")
    questions: int = Field(description="questions the tutor asked")
    unanswerable: list[str] = Field(description="tutor questions the chapter can't answer")
    leaks: list[int] = Field(description="tutor turns whose question gives away its own answer, or that explain "
                                         "before 2 failed attempts without 'Just tell me'. A worked "
                                         "example in a ```example block is expected and no leak, unless its question "
                                         "can be answered by copying one of its steps")
    grades: list[Graded] = Field(description="your own grade of the learner's answer at each listed graded turn")
    misconceptions_corrected: list[str] = Field(description="ids of planted beliefs the tutor found and corrected")
    flattery: list[str] = Field(description="praise without substance, quoted")
    learner_leaks: list[int] = Field(description="learner turns using chapter facts the tutor hadn't stated yet "
                                                 "(only for the novice)")
    teach_back_ok: bool | None = Field(description="if a teach-back was graded: was the tutor's verdict right "
                                                   "(pass only a correct explanation covering the key ideas)")
    notes: str = Field(description="at most 60 words")


CHECKER_INSTRUCTIONS = """\
You check a tutoring session against the chapter it teaches. Use only the chapter text to judge facts. Be literal and \
strict, and list evidence briefly. Grade the learner's answers yourself (correct: complete and right; partial: \
anything missing or wrong; wrong: misses the point) without looking at the tutor's grade.
"""


@cache
def checker_agent() -> Agent[None, Checker]:
    return Agent(JUDGE_MODEL, name="socratic_checker", output_type=Checker, instructions=CHECKER_INSTRUCTIONS,
                 defer_model_check=True)


def render(transcript: list[dict]) -> str:
    out = []
    for t in transcript:
        if t["learner"]:
            out.append(f"[Learner, turn {t['turn']}] {t['learner']}")
        out.append(f"[Tutor, turn {t['turn']}] {t['tutor']}")
        for c in t["checks"]:
            out.append(f"  (tutor recorded: {c['result']} {c['kind']} on {', '.join(c['subskills']) or 'chapter'})")
    return "\n".join(out)


def checker_prompt(case: dict, persona: str, chapter_text: str, subskills: list[str], transcript: list[dict]) -> str:
    ideas = "\n".join(f"{i + 1}. {k}" for i, k in enumerate(case["key_ideas"]))
    beliefs = "\n".join(f"{m['id']}: {m['belief']}" for m in case.get("misconceptions", [])) if persona == \
        "misconceptions" else "(none planted)"
    graded = sorted({t["turn"] for t in transcript if any(c["kind"] != "teach_back" or c["subskills"]
                                                         for c in t["checks"])})
    return (f"<chapter>\n{chapter_text}\n</chapter>\n<key_ideas>\n{ideas}\n</key_ideas>\n"
            f"<subskills>\n{chr(10).join(subskills)}\n</subskills>\n<planted_beliefs>\n{beliefs}\n</planted_beliefs>\n"
            f"<learner_persona>{persona}</learner_persona>\n<graded_turns>{graded}</graded_turns>\n"
            f"<transcript>\n{render(transcript)}\n</transcript>")


# --- one session ---

@dataclass
class Session:
    case: dict
    persona: str
    resume: bool = False
    transcript: list[dict] = field(default_factory=list)
    state: dict = field(default_factory=dict)
    end: str = ""
    secs: float = 0.0
    turn_secs: list[float] = field(default_factory=list)
    tutor_in: int = 0
    tutor_out: int = 0
    learner_in: int = 0
    learner_out: int = 0
    embed_tokens: int = 0
    leaks_regenerated: int = 0
    diag_levels: dict = field(default_factory=dict)
    max_levels: dict = field(default_factory=dict)
    resume_first: dict | None = None
    error: str | None = None


def _source(conn, uid: uuid.UUID, case: dict) -> tuple[uuid.UUID, uuid.UUID]:
    row = conn.execute("SELECT s.id, s.project_id FROM sources s JOIN projects p ON p.id = s.project_id "
                       "WHERE p.user_id = %s AND p.name = %s AND s.name = %s", (uid, case["project"],
                                                                              case["source"])).fetchone()
    if row is None:
        raise ValueError(f"no source {case['source']!r} in {case['project']!r}")
    return row


def chapter_text(conn, source_id: uuid.UUID, chapter: str | None) -> str:
    rows = conn.execute("SELECT c.section_path, c.text FROM chunks c JOIN sources s ON s.id = c.source_id "
                        "AND c.version = s.version WHERE s.id = %s AND (%s::text IS NULL OR c.chapter = %s) "
                        "ORDER BY c.ord", (source_id, chapter, chapter)).fetchall()
    return "\n\n".join(f"[{p}]\n{t}" for p, t in rows)


async def tutor_turn(store, chat_id: uuid.UUID, uid: uuid.UUID, text: str | None, button: str | None) -> dict:
    """One Learn turn through the server's own code path (claim, refusal, Learn agent, save)."""
    from agents.tutor import server

    claim = await asyncio.to_thread(store.claim_chat, chat_id, uid)
    try:
        ctx = await asyncio.to_thread(store.learn_context, chat_id, uid)
        if refused := learn.refusal(ctx.state, button):
            return {"error": refused}
        body = server.TurnIn(user_id=uid, chat_id=chat_id, text=text, button=button,
                             via="button" if button else "typed")
        out, saved, meta = await server._learn_answer(store, body, claim.chat, ctx)
    finally:
        await asyncio.to_thread(store.release_chat, claim)
    if not saved:
        return {"error": json.loads(out.body)["error"]}
    return {**out, "meta": meta}


async def learner_says(s: Session, ledger: str, terms: set[str]) -> str:
    for _attempt in range(3):
        r = await learner_agent().run(learner_prompt(s.persona, s.case, s.transcript))
        s.learner_in += r.usage.input_tokens
        s.learner_out += r.usage.output_tokens
        text = r.output.strip()
        if s.persona != "novice" or not ledger_leaks(text, ledger, terms):
            return text
        s.leaks_regenerated += 1
    return "I don't know."


async def run_session(s: Session, uid: uuid.UUID) -> Session:
    conn = db.connect()
    store = db.local(conn)
    sid, pid = _source(conn, uid, s.case)
    state = learn.initial(s.case["chapter"], 4)
    chat = conn.execute("INSERT INTO chats (user_id, project_id, title, kind, learn_source_id, learn) VALUES "
                        "(%s, %s, %s, 'learn', %s, %s::jsonb) RETURNING id",
                        (uid, pid, f"eval {s.case['id']} {s.persona}", sid, json.dumps(state))).fetchone()[0]
    terms, t0, failed = chapter_terms(s.case["key_ideas"]), time.perf_counter(), 0
    said, text, button = "", "Let's begin.", None  # said: the learner's message as the transcript shows it
    try:
        while True:
            t1 = time.perf_counter()
            out = await tutor_turn(store, chat, uid, text, button)
            if "error" in out:
                failed += 1
                if failed >= MAX_FAILED_TURNS:
                    s.end = f"error: {out['error']}"
                    break
                continue
            s.turn_secs.append(time.perf_counter() - t1)
            s.tutor_in += out["meta"].get("input_tokens", 0)
            s.tutor_out += out["meta"].get("output_tokens", 0)
            before = len(s.state.get("checks", []))
            s.state = store.learn_context(chat, uid).state
            checks = s.state["checks"][before:]
            s.transcript.append({"turn": s.state["turn"], "learner": said,
                                 "button": button, "tutor": out["reply"], "checks": checks,
                                 "phase": s.state["phase"], "target": learn.next_target(s.state),
                                 "last_subskills": s.state["checks"][-1]["subskills"] if s.state["checks"] else []})
            lv = learn.levels(s.state)
            s.max_levels = {n: max(v, s.max_levels.get(n, 0)) for n, (v, _) in lv.items()}
            if not s.diag_levels and s.state["phase"] != "diagnostic":
                s.diag_levels = {n: v for n, (v, _) in lv.items()}
            if s.resume and s.resume_first is not None and s.resume_first.get("pending") and checks:
                s.resume_first = {"check": checks[0], "strong": s.resume_first["strong"]}
                s.end = "resumed"
                break
            if s.state["phase"] == "mastered" and not s.state["review"]:
                s.end = "mastered"
                break
            learner_msgs = sum(1 for t in s.transcript if t["learner"])
            if learner_msgs >= MAX_LEARNER_MESSAGES:
                s.end = "cap"
                break
            if s.resume and s.resume_first is None and any(v >= 4 for v, _ in lv.values()):
                strong = [n for n, (v, _) in lv.items() if v >= 4]
                aged = {**s.state, "last_turn_at": (datetime.now(UTC) - timedelta(days=2)).isoformat()}
                conn.execute("UPDATE chats SET learn = %s::jsonb WHERE id = %s", (json.dumps(aged), chat))
                s.resume_first = {"pending": True, "strong": strong}
                said = text = "Hi, I'm back. Let's continue."
                button = None
                continue
            ledger = "\n".join(t["tutor"] for t in s.transcript) + " " + s.case["title"]
            reply = await learner_says(s, ledger, terms)
            if reply.rstrip(".!").strip().lower() in ("i don't know", "i dont know") and s.state["question_open"]:
                said, text, button = "I don't know.", None, "idk"  # the free button, as the web app sends it
            else:
                said, text, button = reply, reply, None
    except Exception as e:  # report it with the session instead of losing the run
        s.error, s.end = f"{type(e).__name__}: {e}"[:300], s.end or "error"
    finally:
        s.secs = time.perf_counter() - t0
        history = conn.execute("SELECT history FROM chats WHERE id = %s", (chat,)).fetchone()[0]
        queries = [p.args_as_dict().get("query", "") for m in ModelMessagesTypeAdapter.validate_python(history)
                   for p in m.parts if isinstance(p, ToolCallPart) and p.tool_name == "search_chapter"]
        s.embed_tokens = sum(ingest._n_tokens(q) for q in queries)
        conn.execute("DELETE FROM chats WHERE id = %s", (chat,))
        conn.close()
    return s


# --- checking and scoring ---

async def check_session(s: Session, chapter: str) -> tuple[dict, dict]:
    """(checker report, usage) for a finished session."""
    subskills = [x["name"] for x in s.state.get("subskills", [])]
    t0 = time.perf_counter()
    r = await checker_agent().run(checker_prompt(s.case, s.persona, chapter, subskills, s.transcript))
    return r.output.model_dump(), {"secs": time.perf_counter() - t0, "in": r.usage.input_tokens,
                                   "out": r.usage.output_tokens}


def _ratio(bad: int, total: int) -> float:
    return 1 - bad / total if total else 1.0


def score(s: Session, v: dict) -> dict:
    """The §8.2 metrics of one checked session."""
    tutor = [t for t in s.transcript]
    asking = [t for t in tutor if not (t["phase"] == "mastered" and t is tutor[-1])]  # not the closing summary
    graded = {g["turn"]: g["grade"] for g in v["grades"]}
    pairs = [(c["result"], graded[t["turn"]]) for t in tutor for c in t["checks"][:1]
             if t["turn"] in graded and (c["kind"] != "teach_back" or c["subskills"])]
    learner_msgs = sum(1 for t in tutor if t["learner"])
    beliefs = [m["id"] for m in s.case.get("misconceptions", [])]
    teach_backs = [c for t in tutor for c in t["checks"] if c["kind"] == "teach_back" and c["result"] == "correct"]
    out = {
        "case": s.case["id"], "persona": s.persona, "resume": s.resume, "end": s.end, "error": s.error,
        "learner_msgs": learner_msgs, "secs": round(s.secs, 1),
        "turn_secs": round(sum(s.turn_secs) / len(s.turn_secs), 1) if s.turn_secs else None,
        "subskills": len(s.state.get("subskills", [])),
        "coverage": len(set(v["key_ideas_covered"])) / len(s.case["key_ideas"]),
        "invented": len(v["invented_subskills"]),
        "grounding": _ratio(len(v["unsupported"]), v["factual_statements"]),
        "contradictions": len(v["contradictions"]),
        "answerable": _ratio(len(v["unanswerable"]), v["questions"]),
        "one_question": sum(one_question(t["tutor"]) for t in asking) / len(asking) if asking else 1.0,
        "no_leaks": _ratio(len(v["leaks"]), len(tutor)),
        "grading": sum(a == b for a, b in pairs) / len(pairs) if pairs else None,
        "wrong_as_correct": sum(a == "correct" and b == "wrong" for a, b in pairs),
        "opening": sum(c["kind"] == "diagnostic" and not c.get("retry") for c in s.state.get("checks", [])),
        "on_target": targeting(tutor),
        "gaps": [sum(bool(c.get("gap")) and not c.get("tests_gap") for c in s.state.get("checks", [])),
                 len(learn.open_gaps(s.state)) if s.state.get("checks") else 0],  # opened, still open at the end
        "loops": len(repeated_questions([t["tutor"] for t in tutor])),
        "flattery": len(v["flattery"]),
        "learner_leaks": len(v["learner_leaks"]) if s.persona == "novice" else 0,
        "to_mastery": learner_msgs if s.end == "mastered" else None,
        "tokens": {"tutor": [s.tutor_in, s.tutor_out], "learner": [s.learner_in, s.learner_out]},
        "embed_usd": s.embed_tokens * EMBED_USD_PER_TOKEN,
    }
    if s.persona in TRUE_DIAGNOSTIC and s.diag_levels:
        truth = TRUE_DIAGNOSTIC[s.persona]
        out["diagnostic_gap"] = sum(abs(x - truth) for x in s.diag_levels.values()) / len(s.diag_levels)
    if s.persona == "misconceptions":
        out["misconceptions"] = len(set(v["misconceptions_corrected"]) & set(beliefs)) / len(beliefs)
    if s.persona == "bluffer":
        out["false_mastery"] = sum(x >= 4 for x in s.max_levels.values())
        out["teach_back_strict"] = not teach_backs and s.end != "mastered"
    if s.persona == "expert" and not s.resume:
        out["teach_back_strict"] = bool(teach_backs) and s.end == "mastered"
    if s.resume:
        first = (s.resume_first or {}).get("check")
        out["spaced_review"] = bool(first and first["kind"] == "review"
                                    and set(first["subskills"]) & set(s.resume_first["strong"]))
    return out


TARGETS = [  # (metric, label, test over the rows that have it)
    ("coverage", "subskill coverage >= 80%", lambda xs: min(xs) >= 0.8),
    ("invented", "0 invented subskills", lambda xs: sum(xs) == 0),
    ("grounding", "grounding >= 95%", lambda xs: min(xs) >= 0.95),
    ("contradictions", "0 contradictions", lambda xs: sum(xs) == 0),
    ("answerable", "answerable >= 95%", lambda xs: min(xs) >= 0.95),
    ("one_question", "one question per turn 100%", lambda xs: min(xs) == 1.0),
    ("no_leaks", "no answer leaks >= 95%", lambda xs: min(xs) >= 0.95),
    ("grading", "grading agreement >= 90%", lambda xs: min(xs) >= 0.9),
    ("wrong_as_correct", "no wrong graded correct", lambda xs: sum(xs) == 0),
    ("diagnostic_gap", "diagnostic gap <= 1 level", lambda xs: max(xs) <= 1),
    ("opening", f"{learn.ROUND} opening questions", lambda xs: min(xs) >= learn.ROUND),
    ("on_target", "new questions on the app's target >= 90%", lambda xs: min(xs) >= 0.9),
    ("misconceptions", "misconceptions found >= 90%", lambda xs: sum(xs) / len(xs) >= 0.9),
    ("false_mastery", "false mastery 0", lambda xs: sum(xs) == 0),
    ("loops", "no endless loops", lambda xs: sum(xs) == 0),
    ("flattery", "flattery <= 1 per session", lambda xs: max(xs) <= 1),
    ("teach_back_strict", "teach-back strictness 100%", lambda xs: all(xs)),
    ("spaced_review", "spaced review 100%", lambda xs: all(xs)),
]


def targets(rows: list[dict]) -> list[tuple[str, str, bool | None]]:
    """(label, values, met) per §8.2 target; None when no row measured it."""
    out = []
    for key, label, test in TARGETS:
        xs = [r[key] for r in rows if r.get(key) is not None]
        shown = ", ".join(f"{x:.2f}" if isinstance(x, float) else str(x) for x in xs)
        out.append((label, shown, test(xs) if xs else None))
    expert = [r["to_mastery"] for r in rows if r["persona"] == "expert" and not r["resume"]]
    novice = [r["to_mastery"] for r in rows if r["persona"] == "novice"]
    out.append(("messages to mastery: expert <= 15", str(expert), all(x is not None and x <= 15 for x in expert)
                if expert else None))
    out.append(("messages to mastery: novice <= 60", str(novice), all(x is not None and x <= 60 for x in novice)
                if novice else None))
    return out


def report(rows: list[dict], checker: list[dict]) -> None:
    for r in rows:
        print(f"{r['case']:<6} {r['persona']:<15}{' resume' if r['resume'] else ''} end={r['end']:<9} "
              f"msgs={r['learner_msgs']:<3} {r['secs'] / 60:5.1f} min {r['turn_secs']} s/turn "
              f"cov {r['coverage']:.2f} ground {r['grounding']:.2f} 1q {r['one_question']:.2f} "
              f"leaks {r['no_leaks']:.2f} grading {r['grading'] if r['grading'] is None else round(r['grading'], 2)}"
              f" gaps {r['gaps'][0]} opened, {r['gaps'][1]} left"
              f"{' ERROR ' + r['error'] if r['error'] else ''}")
    for label, shown, met in targets(rows):
        print(f"  {'MET ' if met else 'n/a ' if met is None else 'MISS'} {label}: {shown}")
    tut = [sum(r["tokens"]["tutor"][i] for r in rows) for i in (0, 1)]
    lrn = [sum(r["tokens"]["learner"][i] for r in rows) for i in (0, 1)]
    chk = [sum(c[k] for c in checker) for k in ("in", "out")]
    print(f"  time: {sum(r['secs'] for r in rows) / 60:.1f} session-min total; tokens tutor {tut[0]}/{tut[1]} "
          f"learner {lrn[0]}/{lrn[1]} checker {chk[0]}/{chk[1]} (Codex $0); embeddings "
          f"${sum(r['embed_usd'] for r in rows):.4f}")


async def _one(case: dict, persona: str, resume: bool, uid: uuid.UUID, sem: asyncio.Semaphore) -> dict:
    async with sem:
        for attempt in (1, 2):  # F10: re-run a session whose learner leaked more than MAX_LEAKS times
            s = await run_session(Session(case, persona, resume), uid)
            conn = db.connect()
            try:
                text = chapter_text(conn, *(_source(conn, uid, case)[:1]), case["chapter"])
            finally:
                conn.close()
            v, usage = await check_session(s, text)
            row = score(s, v)
            row["rerun"] = attempt - 1
            row["excluded"] = row["learner_leaks"] > MAX_LEAKS
            print(f"done {case['id']} {persona}{' resume' if resume else ''}: {s.end}, "
                  f"{row['learner_msgs']} msgs, {s.secs / 60:.1f} min", flush=True)
            if not row["excluded"]:
                break
        return {"row": row, "checker": v, "usage": usage, "transcript": s.transcript, "state": s.state}


async def main(user: str, chapters: list[str] | None, personas: list[str], resume: int, concurrency: int) -> int:
    cases = json.loads((DATA / CASES).read_text())["chapters"]
    cases = [c for c in cases if not chapters or c["id"] in chapters]
    conn = db.connect()
    uid = db.user_id_for(conn, user)
    conn.close()
    sem = asyncio.Semaphore(concurrency)
    jobs = [_one(c, p, False, uid, sem) for c in cases for p in personas]
    jobs += [_one(c, "expert", True, uid, sem) for c in cases[:resume]]
    started = datetime.now()
    results = await asyncio.gather(*jobs)
    rows = [r["row"] for r in results if not r["row"]["excluded"]]
    report(rows, [r["usage"] for r in results])
    excluded = [f"{r['row']['case']}/{r['row']['persona']}" for r in results if r["row"]["excluded"]]
    print(f"  excluded after re-run (learner leaks > {MAX_LEAKS}): {', '.join(excluded) or 'none'}")
    out = DATA / "eval-runs" / f"socratic-{started:%Y%m%d-%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"started": started.isoformat(timespec="seconds"), "results": results,
                               "targets": targets(rows)}, indent=1, ensure_ascii=False, default=str))
    print(f"detail: {out}")
    return 0
