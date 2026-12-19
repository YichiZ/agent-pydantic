"""Learn mode's rules (design doc §3.7.3, §5.9; socratic-prototype-findings.md §6), as pure functions over the session
state saved in chats.learn. No I/O: the server loads the state, the Learn agent's tools call these, the server saves.

Levels are never set by the model: they are recomputed from the recorded checks every time (levels()). Each function
returns a new state and leaves its input alone; the tool-facing ones also return the message the model sees, which
starts with "Saved", "Recorded" or "Phase" on success and gives the reason otherwise.
"""

import re
from datetime import datetime, timedelta
from typing import Any, Literal

State = dict[str, Any]
Phase = Literal["diagnostic", "learning", "final", "mastered"]
Kind = Literal["diagnostic", "practice", "review", "edge", "teach_back"]
Result = Literal["correct", "partial", "wrong"]

GOALS = (4, 5)
KINDS = ("diagnostic", "practice", "review", "edge", "teach_back")
RESULTS = ("correct", "partial", "wrong")
MIN_SUBSKILLS, MAX_SHORT, MAX_LONG = 4, 8, 10
SHORT_WORDS = 6000  # chapters under this get at most MAX_SHORT subskills
MAX_NAME = 60
MIN_DIAGNOSTIC = 3
DIAGNOSTIC_MAX = 3  # the diagnostic never places above 3
SCAFFOLD_TURNS = 3  # a correct answer this close after a wrong or partial one on the subskill doesn't qualify
SPACING_TURNS = 3  # the 2 checks for 4 and 5 are at least this far apart, with another subskill checked between
HELP = ("hint", "just_tell_me")  # buttons after which the next answer doesn't qualify
RETURN_AFTER = timedelta(days=1)

MASTERED = "this chapter is mastered; press Review to practise it again"
NOT_MASTERED = "Review is for a mastered chapter"
NO_QUESTION = "no Learn question is open"
HINT_USED = "hint already used for this question"
QUIZ_ONLY = "that button is only for quizzes"


def initial(chapter: str | None, goal_level: int) -> State:
    """A new session; the same object start_learn_session (functions.sql) writes."""
    return {"chapter": chapter, "goal_level": goal_level, "phase": "diagnostic", "turn": 0, "subskills": [],
            "checks": [], "events": [], "question_open": False, "hint_used": False, "mastered_at": None,
            "review": False, "final_from": None, "last_turn_at": None}


def restart(state: State) -> State:
    """Start over: same chapter and goal, nothing else."""
    return initial(state["chapter"], state["goal_level"])


# --- levels ---

def _names(state: State) -> list[str]:
    return [s["name"] for s in state["subskills"]]


def _qualifies(i: int, checks: list[dict], events: list[dict]) -> bool:
    """Correct, not scaffolded (no wrong or partial on one of its subskills within SCAFFOLD_TURNS before it), and no
    Hint or Just tell me since the previous check."""
    c = checks[i]
    if c["result"] != "correct":
        return False
    names, t = set(c["subskills"]), c["turn"]
    if any(p["result"] != "correct" and names & set(p["subskills"]) and t - p["turn"] <= SCAFFOLD_TURNS
           for p in checks[:i]):
        return False
    since = checks[i - 1]["turn"] if i else 0
    return not any(e["kind"] in HELP and since < e["turn"] <= t for e in events)


def _spaced(pending: list[int], checks: list[dict], name: str) -> bool:
    """Two of these check indexes are SPACING_TURNS apart with a check on another subskill between them."""
    return any(checks[b]["turn"] - checks[a]["turn"] >= SPACING_TURNS
               and any(name not in checks[k]["subskills"] and checks[k]["subskills"] for k in range(a + 1, b))
               for x, a in enumerate(pending) for b in pending[x + 1:])


def _level(name: str, checks: list[dict], qualifying: list[bool]) -> tuple[int, bool]:
    mine = [i for i, c in enumerate(checks) if name in c["subskills"]]
    level = max((checks[i]["difficulty"] for i in mine if checks[i]["kind"] == "diagnostic" and qualifying[i]),
                default=0)
    pending: list[int] = []  # qualifying checks at the current level (3 or 4)
    for i in (i for i in mine if checks[i]["kind"] != "diagnostic"):
        c = checks[i]
        if qualifying[i]:
            if level < 3:
                level, pending = level + 1, []
            elif level < 5:
                pending.append(i)
                kinds = {checks[k]["kind"] for k in pending}
                if _spaced(pending, checks, name) and (level == 3 or {"edge", "teach_back"} <= kinds):
                    level, pending = level + 1, []
        elif c["result"] != "correct":
            if c["kind"] == "review":
                level = max(level - 1, 0)
            pending = []
    return level, bool(mine)


def levels(state: State) -> dict[str, tuple[int, bool]]:
    """name -> (level 0-5, placed), computed only from the recorded checks."""
    checks, events = state["checks"], state["events"]
    qualifying = [_qualifies(i, checks, events) for i in range(len(checks))]
    return {n: _level(n, checks, qualifying) for n in _names(state)}


def _with_levels(state: State) -> State:
    lv = levels(state)
    return {**state, "subskills": [{**s, "level": lv[s["name"]][0], "placed": lv[s["name"]][1]}
                                   for s in state["subskills"]]}


def _below_goal(state: State) -> list[str]:
    return [f"{n} ({lv}/{state['goal_level']})" for n, (lv, _) in levels(state).items() if lv < state["goal_level"]]


def _map(state: State) -> str:
    return "; ".join(f"{n} {lv}" if placed else f"{n} not placed" for n, (lv, placed) in levels(state).items())


# --- the Learn agent's tools ---

def set_subskills(state: State, subskills: list[dict], outline: list[str], words: int) -> tuple[State, str]:
    """Once, in the diagnostic: 4-8 subskills (4-10 for a chapter of SHORT_WORDS or more), each tied to sections
    from the chapter's outline."""
    if state["subskills"]:
        return state, "Subskills are already set for this session; keep using them."
    most = MAX_LONG if words >= SHORT_WORDS else MAX_SHORT
    if not MIN_SUBSKILLS <= len(subskills) <= most:
        return state, f"Refused: give {MIN_SUBSKILLS}-{most} subskills for this chapter ({words} words)."
    names = [str(s.get("name", "")).strip() for s in subskills]
    if any(not n or len(n) > MAX_NAME for n in names):
        return state, f"Refused: every subskill needs a name of 1-{MAX_NAME} characters."
    if len({n.casefold() for n in names}) < len(names):
        return state, "Refused: a subskill name appears twice."
    known = set(outline)
    unknown = sorted({sec for s in subskills for sec in s.get("sections", []) if sec not in known})
    if unknown or any(not s.get("sections") for s in subskills):
        return state, ("Refused: every subskill needs sections from the chapter outline, exactly as listed. Unknown: "
                       + (", ".join(unknown) or "(a subskill with none)"))
    saved = [{"name": n, "sections": list(s["sections"])} for n, s in zip(names, subskills)]
    return _with_levels({**state, "subskills": saved}), f"Saved {len(saved)} subskills."


def _check_refusal(state: State, subskills: list[str], kind: str, difficulty: int | None) -> str | None:
    phase = state["phase"]
    if not state["subskills"]:
        return "Refused: call set_subskills first."
    if phase == "mastered" and not state["review"]:
        return "Refused: the chapter is mastered."
    if kind not in KINDS:
        return f"Refused: kind must be one of {', '.join(KINDS)}."
    unknown = [n for n in subskills if n not in _names(state)]
    if unknown:
        return f"Refused: unknown subskill {', '.join(unknown)}. Use names from set_subskills: {', '.join(_names(state))}."
    low = 0 if kind == "teach_back" else 1
    if not low <= len(set(subskills)) <= 2 or len(set(subskills)) < len(subskills):
        return f"Refused: name 1 or 2 different subskills ({'0-2 for a teach-back' if low == 0 else 'the ones the answer needed'})."
    if (kind == "diagnostic") != (phase == "diagnostic"):
        return ("Refused: the diagnostic records only kind 'diagnostic'; call set_phase('learning') when it is done."
                if phase == "diagnostic" else "Refused: the diagnostic is over; use practice, review, edge or teach_back.")
    if kind == "diagnostic" and difficulty not in range(1, DIAGNOSTIC_MAX + 1):
        return f"Refused: a diagnostic check needs the question's difficulty, 1-{DIAGNOSTIC_MAX}."
    return None


def record_check(state: State, subskills: list[str], result: str, kind: str,
                 difficulty: int | None = None) -> tuple[State, str]:
    """Saves one graded answer for 1-2 subskills (a teach-back may name none: it covers the chapter). A failed check in
    the final, or a failed review after mastery, sends the session back to learning."""
    if result not in RESULTS:
        return state, f"Refused: result must be one of {', '.join(RESULTS)}."
    if refused := _check_refusal(state, subskills, kind, difficulty):
        return state, refused
    check = {"subskills": list(subskills), "result": result, "kind": kind, "turn": state["turn"],
             "difficulty": difficulty if kind == "diagnostic" else None}
    new = {**state, "checks": [*state["checks"], check]}
    counts = _qualifies(len(new["checks"]) - 1, new["checks"], new["events"])
    note = "" if counts or result != "correct" else (
        " It doesn't count toward a level (it came right after a wrong or partial answer, a hint or Just tell me): "
        "come back to it later with a fresh question.")
    before, after = levels(state), levels(new)
    waiting = [n for n in subskills if counts and kind != "diagnostic" and after[n][0] == before[n][0] >= 3
               and after[n][0] < 5]
    if waiting:
        note += (f" Counted toward the next level of {', '.join(waiting)}: it rises after another correct answer at "
                 f"least {SPACING_TURNS} turns later, with another subskill asked in between.")
    below = _below_goal(new)
    if below and (new["phase"] == "final" or (new["phase"] == "mastered" and new["review"])):
        new = {**new, "phase": "learning", "review": False, "final_from": None}
        note += f" Back to learning: below the goal now: {', '.join(below)}."
    new = _with_levels(new)
    return new, f"Recorded.{note} Levels: {_map(new)}."


def set_phase(state: State, phase: str) -> tuple[State, str]:
    """diagnostic -> learning (after MIN_DIAGNOSTIC diagnostic checks) -> final (every subskill at the goal) ->
    mastered (a correct check per subskill since the final began and a correct teach-back among the last 2 checks).
    Final -> learning is allowed (a failed teach-back). In a review after mastery, 'mastered' ends the review."""
    cur, checks = state["phase"], state["checks"]
    if phase == "learning":
        if cur == "final":  # final_from stays: the final-check answers already given still count on return
            return {**state, "phase": "learning"}, "Phase: learning."
        if cur != "diagnostic":
            return state, f"Refused: the session is in {cur}."
        n = sum(c["kind"] == "diagnostic" for c in checks)
        if not state["subskills"] or n < MIN_DIAGNOSTIC:
            return state, f"Refused: ask at least {MIN_DIAGNOSTIC} diagnostic questions first ({n} recorded)."
        return {**state, "phase": "learning"}, "Phase: learning."
    if phase == "final":
        if cur != "learning":
            return state, f"Refused: the final check comes after learning (now: {cur})."
        if below := _below_goal(state):
            return state, f"Refused: still below the goal: {', '.join(below)}. Keep teaching these."
        start = len(checks) if state["final_from"] is None else state["final_from"]
        return {**state, "phase": "final", "final_from": start}, "Phase: final."
    if phase == "mastered":
        return _master(state)
    return state, f"Refused: no move to {phase!r}; the phases are diagnostic, learning, final, mastered."


def _master(state: State) -> tuple[State, str]:
    cur, checks = state["phase"], state["checks"]
    if cur == "mastered" and state["review"]:
        started = max((e["turn"] for e in state["events"] if e["kind"] == "review"), default=0)
        if not any(c["turn"] >= started for c in checks):
            return state, "Refused: record at least one review check before ending the review."
        return {**state, "review": False}, "Phase: mastered (review done)."
    if cur != "final":
        return state, f"Refused: mastered comes after the final check (now: {cur})."
    since = checks[state["final_from"]:]
    missing = [n for n in _names(state) if not any(c["result"] == "correct" and n in c["subskills"] for c in since)]
    if missing:
        return state, f"Refused: no correct final-check answer yet on {', '.join(missing)}."
    if not any(c["kind"] == "teach_back" and c["result"] == "correct" for c in checks[-2:]):
        return state, "Refused: the teach-back must be passed (and be one of the last 2 checks) before mastered."
    return {**state, "phase": "mastered", "mastered_at": state.get("last_turn_at")}, "Phase: mastered."


# --- turns ---

_QUESTION_END = re.compile(r"\?[\s*_\"'”’)\]]*$")


def asks_question(reply: str) -> bool:
    """The reply ends with a question (trailing markdown and quotes allowed)."""
    return bool(_QUESTION_END.search(reply))


def refusal(state: State, button: str | None) -> str | None:
    """Why this turn can't run now, or None."""
    if button == "end_quiz":
        return QUIZ_ONLY
    if button == "review":
        return None if state["phase"] == "mastered" and not state["review"] else NOT_MASTERED
    if button == "start_over":
        return None
    if state["phase"] == "mastered" and not state["review"]:
        return MASTERED
    if button in ("idk", "hint") and not state["question_open"]:
        return NO_QUESTION
    if button == "hint" and state["hint_used"]:
        return HINT_USED
    return None


def start_turn(state: State, button: str | None, now: datetime) -> State:
    """A learner turn begins: count it, log a help or review button, stamp the time."""
    t = state["turn"] + 1
    events = [*state["events"], {"kind": button, "turn": t}] if button in (*HELP, "review") else state["events"]
    return {**state, "turn": t, "events": events, "review": state["review"] or button == "review",
            "last_turn_at": now.isoformat()}


def end_turn(state: State, reply: str, button: str | None) -> State:
    """After the reply: is a question open, and was its hint used (a Hint keeps the same question open)."""
    open_ = asks_question(reply)
    return {**state, "question_open": open_, "hint_used": open_ and button == "hint"}


def resume_note(state: State, now: datetime) -> str | None:
    """For a learner back after RETURN_AFTER or more: the subskills at 4+ the first question must re-test."""
    last = state.get("last_turn_at")
    if not last or now - datetime.fromisoformat(last) < RETURN_AFTER:
        return None
    strong = [n for n, (lv, _) in levels(state).items() if lv >= 4]
    if not strong:
        return None
    days = (now - datetime.fromisoformat(last)).days
    return (f"The learner is back after {days} day(s). Your first question re-tests one of these, without warning "
            f"(record it as kind 'review'): {', '.join(strong)}.")


def view(state: State, has_messages: bool) -> dict[str, Any]:
    """What the browser draws: the /turn response's `learn`."""
    lv = levels(state)
    phase = state["phase"]
    if not has_messages:
        next_action = "start"
    elif phase == "mastered" and not state["review"]:
        next_action = "review"
    elif state["question_open"]:
        next_action = "answer"
    else:
        next_action = None
    return {"phase": phase, "goal_level": state["goal_level"],
            "subskills": [{"name": n, "level": lv[n][0], "placed": lv[n][1]} for n in _names(state)],
            "diagnostic_checks": sum(c["kind"] == "diagnostic" for c in state["checks"]),
            "question_open": state["question_open"], "hint_used": state["hint_used"], "next_action": next_action}
