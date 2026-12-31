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
MAX_GAP = 160
DIAGNOSTIC_MAX = 3  # the diagnostic never places above 3
SCAFFOLD_TURNS = 3  # a correct answer this close after a wrong or partial one on the subskill doesn't qualify
SPACING_TURNS = 3  # the 2 checks for 4 and 5 are at least this far apart, with another subskill checked between
HELP = ("hint", "just_tell_me")  # buttons after which the next answer doesn't qualify
ROUND = 5  # questions per round, second tries aside; the first round is the opening, and each gets a review
LEGACY_ROUND = 10  # what it was in sessions saved without `round_ends`
UNPLACED_LEVEL = 2  # a subskill the opening didn't reach starts here on its first answer that counts
REVIEWED = "round_review"  # its button and event: the learner has just read answers, so the next one doesn't qualify
NO_GIVEAWAY = ("The learner must supply what was missing: don't name it, hint at it or offer it as a choice in the question.")
EXAMPLE = "example"  # event: a gap's worked example was shown; the next answer leans on it, so it doesn't qualify
EXAMPLE_BLOCK = "```example"  # how the reply marks one (the page draws it as steps)
RETURN_AFTER = timedelta(days=1)

MASTERED = "this chapter is mastered; press Review to practise it again"
NOT_MASTERED = "Review is for a mastered chapter"
NO_QUESTION = "no Learn question is open"
HINT_USED = "hint already used for this question"
NO_ROUND = "no finished round is waiting for a review"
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


def _unhelped(i: int, checks: list[dict], events: list[dict]) -> bool:
    """Correct, with no Hint, Just tell me, round review or worked example since the previous check."""
    since, t = checks[i - 1]["turn"] if i else 0, checks[i]["turn"]
    return checks[i]["result"] == "correct" and not any(
        e["kind"] in (*HELP, REVIEWED, EXAMPLE) and since < e["turn"] <= t for e in events)


def _qualifies(i: int, checks: list[dict], events: list[dict]) -> bool:
    """Correct, unhelped, no second try and not scaffolded (no wrong or partial on one of its subskills within
    SCAFFOLD_TURNS before it)."""
    names, t = set(checks[i]["subskills"]), checks[i]["turn"]
    return _unhelped(i, checks, events) and not checks[i].get("retry") and not any(
        p["result"] != "correct" and names & set(p["subskills"]) and t - p["turn"] <= SCAFFOLD_TURNS
        for p in checks[:i])


def _spaced(pending: list[int], checks: list[dict], name: str) -> bool:
    """Two of these check indexes are SPACING_TURNS apart with a check on another subskill between them."""
    return any(checks[b]["turn"] - checks[a]["turn"] >= SPACING_TURNS
               and any(name not in checks[k]["subskills"] and checks[k]["subskills"] for k in range(a + 1, b))
               for x, a in enumerate(pending) for b in pending[x + 1:])


def _level(name: str, checks: list[dict], qualifying: list[bool], unplaced: bool) -> tuple[int, bool]:
    """`unplaced`: the opening ended without a question on it, so its first answer that counts places it, unless a
    miss came before."""
    mine = [i for i, c in enumerate(checks) if name in c["subskills"] and not c.get("retry")]
    level = max((checks[i]["difficulty"] for i in mine if checks[i]["kind"] == "diagnostic" and qualifying[i]),
                default=0)
    pending: list[int] = []  # qualifying checks at the current level (3 or 4)
    for i in (i for i in mine if checks[i]["kind"] != "diagnostic"):
        c = checks[i]
        if qualifying[i]:
            if level < 3:
                level, pending, unplaced = UNPLACED_LEVEL if unplaced else level + 1, [], False
            elif level < 5:
                pending.append(i)
                kinds = {checks[k]["kind"] for k in pending}
                if _spaced(pending, checks, name) and (level == 3 or {"edge", "teach_back"} <= kinds):
                    level, pending = level + 1, []
        elif c["result"] != "correct":
            if c["kind"] == "review" and not (c.get("final") and c["result"] == "partial"):  # that gets a follow-up
                level = max(level - 1, 0)
            pending, unplaced = [], False
    return level, bool(mine)


def _qualifying(state: State) -> list[bool]:
    return [_qualifies(i, state["checks"], state["events"]) for i in range(len(state["checks"]))]


def levels(state: State) -> dict[str, tuple[int, bool]]:
    """name -> (level 0-5, placed), computed only from the recorded checks."""
    qualifying = _qualifying(state)
    return {n: _level(n, state["checks"], qualifying, n in state.get("unplaced", [])) for n in _names(state)}


# --- gaps: the specific ideas missed, also computed only from the recorded checks ---

def open_gaps(state: State) -> list[dict]:
    """[{id, subskill, text}], oldest first. A wrong or partial answer opens one (its id is the check's number) unless
    it tested a gap already open, which then stays open under its latest wording. A gap closes on a qualifying answer
    to a question that tested it; in the final check, where the subskill is already at the goal, any unhelped correct
    answer does, even right after the miss. Mastering the chapter clears the slate (gaps_from)."""
    found: dict[int, dict] = {}
    start, qualifying = state.get("gaps_from", 0), _qualifying(state)
    for i, c in enumerate(state["checks"][start:], start):
        tested, text = c.get("tests_gap"), c.get("gap")
        if tested in found:
            if qualifying[i] or (c.get("final") and _unhelped(i, state["checks"], state["events"])):
                found = {k: g for k, g in found.items() if k != tested}
            elif c["result"] != "correct" and text:
                found = {**found, tested: {**found[tested], "text": text}}
        elif text:
            found = {**found, i + 1: {"id": i + 1, "subskill": c["subskills"][0], "text": text}}
    return list(found.values())


def _gap_list(gaps: list[dict]) -> str:
    return "; ".join(f"#{g['id']} {g['subskill']}: {g['text']}" for g in gaps)


# --- second tries and rounds ---

def second_try(state: State) -> dict | None:
    """The miss just recorded, while its one second try is still to be answered."""
    last = state["checks"][-1] if state["checks"] else {}
    return last if last.get("retry_due") else None


def _questions(checks: list[dict]) -> list[dict]:
    return [c for c in checks if not c.get("retry")]


def round_ends(state: State) -> list[int]:
    """How many checks there were when each finished round ended."""
    return state.get("round_ends", list(range(LEGACY_ROUND, len(state["checks"]) + 1, LEGACY_ROUND)))


def _close_round(state: State, ends: list[int]) -> State:
    """After a check: ends the open round once it has ROUND questions and no second try to come."""
    asked = len(_questions(state["checks"][ends[-1] if ends else 0:]))
    done = asked >= ROUND and not second_try(state)
    return {**state, "round_ends": [*ends, len(state["checks"])] if done else ends}


# --- what to ask next ---

def _last_turn(state: State, name: str, missed: bool = False) -> int | None:
    return max((c["turn"] for c in state["checks"] if name in c["subskills"]
                and (not missed or c["result"] != "correct")), default=None)


def _ready(state: State, name: str, level: int) -> bool:
    """A correct answer to the next question on it would count (see _qualifies and _spaced)."""
    turn, asked, missed = state["turn"] + 1, _last_turn(state, name), _last_turn(state, name, missed=True)
    return ((missed is None or turn - missed > SCAFFOLD_TURNS)
            and (level < 3 or asked is None or turn - asked >= SPACING_TURNS))


def _next_second_try(state: State, miss: dict) -> str:
    # Its own number is the fallback: a late review can take away the older gap it tested.
    gaps, ids = {g["id"]: g for g in open_gaps(state)}, (miss["tests_gap"], len(state["checks"]))
    gap = next((gaps[i] for i in ids if i in gaps), None)
    about = f"{gap['subskill']}, gap #{gap['id']} ({gap['text']})" if gap else miss["subskills"][0]
    difficulty = f", at difficulty {max(miss['difficulty'] - 1, 1)}" if miss["difficulty"] else ""
    return (f"a second try at {about}{difficulty}: one easier, narrower question on exactly this idea. Make it easier with "
            f"a simpler, more concrete case or by asking for one step of it. {NO_GIVEAWAY}")


def _next_diagnostic(state: State) -> str:
    checks, names = _questions(state["checks"]), _names(state)
    if _opening_done(state):
        return "the opening is done: call set_phase('learning')."
    left, question = ROUND - len(checks), f"opening question {len(checks) + 1} of {ROUND}"
    unasked = [n for n, (_, placed) in levels(state).items() if not placed]
    if len(unasked) > left:
        return (f"{question}: ask one question that needs both {unasked[0]} and {unasked[1]} (or only the first, if "
                "they don't combine), at difficulty 2.")
    if unasked:
        return f"{question}: ask about {unasked[0]}, at difficulty 2."
    asked = {n: [c for c in checks if n in c["subskills"]] for n in names}
    last = checks[-1]["subskills"]
    # Dig where answers were missed, the least-asked first; a clean sheet gets harder questions the same way.
    name = min(names, key=lambda n: (n in last, not _ready(state, n, 0),
                                     all(c["result"] == "correct" for c in asked[n]), len(asked[n])))
    before = asked[name][-1]
    step = 1 if before["result"] == "correct" else -1
    difficulty = min(max(before["difficulty"] + step, 1), DIAGNOSTIC_MAX)
    return f"{question}: ask about {name} from another angle, at difficulty {difficulty}."


def _next_practice(state: State) -> tuple[str, int | None]:
    """(what to ask next, the open gap it is about)."""
    lv, gaps = levels(state), open_gaps(state)
    first_gap = {g["subskill"]: g for g in reversed(gaps)}  # the oldest open gap of each
    last = state["checks"][-1]["subskills"] if state["checks"] else []
    todo = sorted((n for n in lv if n in first_gap or lv[n][0] < state["goal_level"]),
                  key=lambda n: (n not in first_gap, lv[n][0]))
    if not todo:
        return "every subskill is at the goal and no gap is open: call set_phase('final').", None
    fresh = [n for n in todo if n not in last]
    ready = [n for n in fresh if _ready(state, n, lv[n][0])]
    known = sorted((n for n in lv if n not in todo and n not in last), key=lambda n: _last_turn(state, n) or 0)
    if not ready and known:
        return f"a quick review of {known[0]} (kind 'review'), to space out {todo[0]}.", None
    name = (ready or fresh or todo)[0]
    gap = first_gap.get(name)
    if not gap:
        level, placed = lv[name]
        return f"{name} ({f'level {level}, no open gap' if placed else 'not placed yet: ask a medium question'}).", None
    shown = any(e["kind"] == EXAMPLE and e.get("gap") == gap["id"] for e in state["events"])
    how = (f"a fresh question that tests exactly this idea. {NO_GIVEAWAY}" if shown else
           "show me first: a worked example of exactly this idea, then a question that needs it in a different case.")
    return f"{name}, gap #{gap['id']} ({gap['text']}): {how}", gap["id"]


def _unasked_in_final(state: State) -> list[str]:
    """The subskills with no correct answer since the final check began."""
    since = state["checks"][state["final_from"]:]
    return [n for n in _names(state) if not any(c["result"] == "correct" and n in c["subskills"] for c in since)]


def _explained(state: State) -> bool:
    """A teach-back was given since the final check began: correct, or partial with what it missed opened as a gap."""
    return any(c["kind"] == "teach_back" and (c["result"] == "correct" or (c["result"] == "partial" and c.get("gap")))
               for c in state["checks"][state["final_from"]:])


def _next_final(state: State) -> str:
    if gaps := open_gaps(state):
        g = gaps[0]
        return (f"{g['subskill']}, gap #{g['id']} ({g['text']}): ask about exactly this idea now, in one plain question "
                "that doesn't give any of it away.")
    if left := _unasked_in_final(state)[:2]:
        return (f"a final question that needs both {left[0]} and {left[1]} (or only the first, if they don't combine)."
                if len(left) > 1 else f"a final question on {left[0]}.")
    if not _explained(state):
        return "the teach-back: ask them to explain the chapter to a teammate who hasn't read it."
    return ("if the explanation left out another idea, ask about that one now; otherwise the final check is passed: "
            "call set_phase('mastered').")


def next_target(state: State) -> str | None:
    """What the tutor should ask about once it moves on from the current idea; None in a review and once mastered."""
    if not state["subskills"]:
        return None
    if miss := second_try(state):
        return _next_second_try(state, miss)
    if state["phase"] == "diagnostic":
        return _next_diagnostic(state)
    if state["phase"] == "final":
        return _next_final(state)
    return _next_practice(state)[0] if state["phase"] == "learning" else None


def _with_levels(state: State) -> State:
    lv, gaps = levels(state), open_gaps(state)
    return {**state, "subskills": [{**s, "level": lv[s["name"]][0], "placed": lv[s["name"]][1],
                                    "gaps": [g["text"] for g in gaps if g["subskill"] == s["name"]]}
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
    new = _with_levels({**state, "subskills": saved})
    return new, f"Saved {len(saved)} subskills. Next: {next_target(new)}"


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
    if kind == "diagnostic" and _opening_done(state):
        return (f"Refused: the {ROUND} opening questions are done; call set_phase('learning'), then "
                "record this answer as practice.")
    return None


def _opening_done(state: State) -> bool:
    return len(_questions(state["checks"])) >= ROUND and not second_try(state)


def _gap_refusal(state: State, subskills: list[str], result: str, gap: str, tests_gap: int | None) -> str | None:
    if state["phase"] == "final" and result != "correct" and not subskills:
        return "Refused: name the subskill the explanation missed (the first, if several) and its `gap`."
    if gap and not subskills:
        return "Refused: a gap belongs to a subskill; name it."
    if len(gap) > MAX_GAP:
        return f"Refused: describe the gap in at most {MAX_GAP} characters."
    here = [g for g in open_gaps(state) if g["subskill"] in subskills]
    if tests_gap and tests_gap not in {g["id"] for g in here}:
        return f"Refused: gap #{tests_gap} isn't open on {', '.join(subskills)}. Open there: {_gap_list(here) or 'none'}."
    if here and tests_gap is None:
        return (f"Refused: say in tests_gap which open gap the question tested, or 0 for none: {_gap_list(here)}.")
    if result != "correct" and subskills and not gap and not tests_gap:
        return "Refused: a wrong or partial answer needs `gap`: the specific idea the learner got wrong or left out."
    return None


def record_check(state: State, subskills: list[str], result: str, kind: str,
                 difficulty: int | None = None, gap: str | None = None,
                 tests_gap: int | None = None) -> tuple[State, str]:
    """Saves one graded answer for 1-2 subskills (a teach-back may name none: it covers the chapter). In the
    final check a partial answer gets one follow-up on the spot; a wrong one, or a follow-up missed again, sends the
    session back to learning, and so does a failed review after mastery. In the opening and in learning, a miss gets
    one second try (`retry_due`), unless the learner pressed Just tell me; the next answer on it is that `retry`.
    `gap`: the idea a wrong or partial answer missed. `tests_gap`: the open gap the question tested (0: none)."""
    if result not in RESULTS:
        return state, f"Refused: result must be one of {', '.join(RESULTS)}."
    if refused := _check_refusal(state, subskills, kind, difficulty):
        return state, refused
    gap = (gap or "").strip() if result != "correct" else ""
    if refused := _gap_refusal(state, subskills, result, gap, tests_gap):
        return state, refused
    check = {"subskills": list(subskills), "result": result, "kind": kind, "turn": state["turn"],
             "difficulty": difficulty if kind == "diagnostic" else None, "gap": gap or None,
             "tests_gap": tests_gap or None, **({"final": True} if state["phase"] == "final" else {})}
    miss, told = second_try(state), {"kind": "just_tell_me", "turn": state["turn"]} in state["events"]
    if miss and miss["turn"] < state["turn"] and set(miss["subskills"]) & set(subskills):
        check = {**check, "retry": True}
    elif result != "correct" and subskills and state["phase"] in ("diagnostic", "learning") and not told:
        check = {**check, "retry_due": True}
    new = _close_round({**state, "checks": [*state["checks"], check]}, round_ends(state))
    counts = _qualifies(len(new["checks"]) - 1, new["checks"], new["events"])
    note = "" if counts or result != "correct" else (
        " It doesn't count toward a level (it came right after a wrong or partial answer, a hint, Just tell me, a worked example or a review): "
        "come back to it later with a fresh question.")
    before, after = levels(state), levels(new)
    waiting = [n for n in subskills if counts and kind != "diagnostic" and after[n][0] == before[n][0] >= 3
               and after[n][0] < 5]
    if waiting:
        note += (f" Counted toward the next level of {', '.join(waiting)}: it rises after another correct answer at "
                 f"least {SPACING_TURNS} turns later, with another subskill asked in between.")
    below = _below_goal(new)
    if new["phase"] == "final" and (result == "wrong" or (result == "partial" and tests_gap)):
        new = {**new, "phase": "learning"}  # final_from stays: what the final check already showed still counts
        note += " Back to learning: this idea needs practice first."
    elif below and new["phase"] == "mastered" and new["review"]:
        new = {**new, "phase": "learning", "review": False, "final_from": None}
        note += f" Back to learning: below the goal now: {', '.join(below)}."
    new = _with_levels(new)
    if tests_gap and tests_gap not in {g["id"] for g in open_gaps(new)}:
        note += f" Gap #{tests_gap} is closed."
    if check.get("retry") and result != "correct":
        note += " Missed again: explain this idea now in 2-4 sentences with a citation. Its gap stays open for later."
    target = next_target(new)
    when = "right away" if second_try(new) else "when you move on from this idea"
    return new, (f"Recorded.{note} Levels: {_map(new)}. Open gaps: {_gap_list(open_gaps(new)) or 'none'}."
                 + (f" Next, {when}: {target}" if target else ""))


def set_phase(state: State, phase: str) -> tuple[State, str]:
    """diagnostic -> learning (after ROUND questions and their second tries) -> final (every
    subskill at the goal, no gap open) -> mastered (since the final began: a correct check per subskill and a teach-back,
    with no gap open). Only record_check moves final back to learning. In a review after mastery, 'mastered' ends the review."""
    cur, checks = state["phase"], state["checks"]
    if phase == "learning":
        if cur == "final":
            return state, f"Refused: stay in the final check; the app goes back itself if needed. Next: {next_target(state)}"
        if cur != "diagnostic":
            return state, f"Refused: the session is in {cur}."
        if not state["subskills"]:
            return state, "Refused: call set_subskills first."
        if not _opening_done(state):
            return state, (f"Refused: ask all {ROUND} opening questions first ({len(_questions(checks))} recorded). "
                           f"Next: {next_target(state)}")
        new = {**state, "phase": "learning", "unplaced": [n for n, (_, placed) in levels(state).items() if not placed]}
        return new, (f"Phase: learning. Open gaps: {_gap_list(open_gaps(new)) or 'none'}. "
                     f"Start with: {next_target(new)}")
    if phase == "final":
        if cur != "learning":
            return state, f"Refused: the final check comes after learning (now: {cur})."
        if below := _below_goal(state):
            return state, f"Refused: still below the goal: {', '.join(below)}. Keep teaching these."
        if gaps := open_gaps(state):
            return state, f"Refused: gaps still open: {_gap_list(gaps)}. Close each with a fresh question on it."
        start = len(checks) if state["final_from"] is None else state["final_from"]
        new = {**state, "phase": "final", "final_from": start}
        return new, f"Phase: final. Next: {next_target(new)}"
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
    if gaps := open_gaps(state):
        return state, f"Refused: gaps still open: {_gap_list(gaps)}. Next: {next_target(state)}"
    if missing := _unasked_in_final(state):
        return state, f"Refused: no correct final-check answer yet on {', '.join(missing)}."
    if not _explained(state):
        return state, "Refused: the learner hasn't passed a teach-back in the final check yet."
    return _with_levels({**state, "phase": "mastered", "mastered_at": state.get("last_turn_at"),
                         "gaps_from": len(checks)}), "Phase: mastered."


# --- round reviews ---

def round_to_review(state: State) -> int | None:
    """The last finished round (from 1) if it has no review yet."""
    number = len(round_ends(state))
    return number if number and all(r["round"] != number for r in state.get("reviews", [])) else None


def _round_indexes(state: State, number: int) -> list[int]:
    start, end = [0, *round_ends(state)][number - 1:number + 1]
    return [i for i in range(start, end) if not state["checks"][i].get("retry")]


def round_checks(state: State, number: int) -> list[dict]:
    """The questions of a finished round (from 1), without the second tries."""
    return [state["checks"][i] for i in _round_indexes(state, number)]


def save_review(state: State, number: int, items: list[dict]) -> State:
    """Saves a round's review: per question {question, reply, answer, missing, complete}. A partial answer the review
    finds complete becomes correct and its gap goes; no grade is ever lowered or a wrong one raised."""
    checks = round_checks(state, number)
    raised = [c["result"] == "partial" and i["complete"] for c, i in zip(checks, items, strict=True)]
    graded = [{**c, "result": "correct", "gap": None} if up else c for c, up in zip(checks, raised)]
    saved = [{"question": i["question"], "reply": i["reply"], "result": c["result"], "answer": i["answer"],
              "missing": "" if c["result"] == "correct" else i["missing"], "raised": up}
             for c, i, up in zip(graded, items, raised)]
    regraded = dict(zip(_round_indexes(state, number), graded))
    return _with_levels({
        **state, "checks": [regraded.get(i, c) for i, c in enumerate(state["checks"])],
        "reviews": [*state.get("reviews", []), {"round": number, "items": saved}],
        "events": [*state["events"], {"kind": REVIEWED, "turn": state["turn"] + 1}]})


# --- turns ---

_QUESTION_END = re.compile(r"\?[\s*_\"'”’)\]]*$")


def asks_question(reply: str) -> bool:
    """The reply ends with a question (trailing markdown and quotes allowed)."""
    return bool(_QUESTION_END.search(reply))


def refusal(state: State, button: str | None) -> str | None:
    """Why this turn can't run now, or None."""
    if button == "end_quiz":
        return QUIZ_ONLY
    if button == REVIEWED:
        return None if round_to_review(state) else NO_ROUND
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
    """After the reply: is a question open, was its hint used (a Hint keeps the same question open), and did it show a
    worked example: logged for the gap the app had named, so each gap gets one."""
    open_ = asks_question(reply)
    if EXAMPLE_BLOCK in reply and state["phase"] == "learning" and state["subskills"]:
        shown = {"kind": EXAMPLE, "turn": state["turn"] + 1, "gap": _next_practice(state)[1]}
        state = {**state, "events": [*state["events"], shown]}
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
    lv, gaps = levels(state), open_gaps(state)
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
            "subskills": [{"name": n, "level": lv[n][0], "placed": lv[n][1],
                           "gaps": [g["text"] for g in gaps if g["subskill"] == n]} for n in _names(state)],
            "diagnostic_checks": sum(c["kind"] == "diagnostic" for c in state["checks"]),
            "question_open": state["question_open"], "hint_used": state["hint_used"], "next_action": next_action}
