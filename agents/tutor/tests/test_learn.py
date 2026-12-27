"""Learn mode's level rules (learn.py): pure functions over the session's saved state, one test per rule of design doc
§3.7.3 and socratic-prototype-findings.md §6."""

from datetime import UTC, datetime, timedelta

import pytest

from agents.tutor import learn

NAMES = ["Tokens", "Sampling", "Attention", "Caching"]
OUTLINE = ["LLM › Tokens", "LLM › Sampling", "LLM › Attention", "LLM › Caching"]
NOW = datetime(2026, 12, 19, 12, tzinfo=UTC)


def session(goal: int = 4, names=NAMES) -> dict:
    s = learn.initial("Ch", goal)
    s, msg = learn.set_subskills(s, [{"name": n, "sections": [OUTLINE[i % 4]]} for i, n in enumerate(names)],
                                 OUTLINE, 3000)
    assert msg.startswith("Saved"), msg
    return s


def turn(s: dict, button: str | None = None) -> dict:
    return learn.start_turn(s, button, NOW)


def check(s, names, result="correct", kind="practice", difficulty=None, gap="misses why", tests=0) -> tuple[dict, str]:
    names = names if isinstance(names, list) else [names]
    return learn.record_check(turn(s), names, result, kind, difficulty, gap if names else None, tests)


def ok(s, *args, **kw) -> dict:
    s, msg = check(s, *args, **kw)
    assert msg.startswith("Recorded"), msg
    return s


def level(s, name) -> int:
    return learn.levels(s)[name][0]


def placed(s, name) -> bool:
    return learn.levels(s)[name][1]


def diagnosed(s=None, grants=(("Tokens", 2), ("Sampling", 1), ("Attention", 3))) -> dict:
    """Past the 10 opening questions: `grants` answered right, over and over; every other subskill asked once, wrong."""
    s = s or session()
    for n in learn._names(s):
        if n not in dict(grants):
            s = ok(s, n, "wrong", kind="diagnostic", difficulty=1)
    for name, d in (grants * 10)[:10 - len(s["checks"])]:
        s = ok(s, name, kind="diagnostic", difficulty=d)
    s, msg = learn.set_phase(s, "learning")
    assert msg.startswith("Phase"), msg
    return s


def test_initial_state_matches_the_sql_starter():
    assert learn.initial(None, 4) == {
        "chapter": None, "goal_level": 4, "phase": "diagnostic", "turn": 0, "subskills": [], "checks": [],
        "events": [], "question_open": False, "hint_used": False, "mastered_at": None, "review": False,
        "final_from": None, "last_turn_at": None}


# --- set_subskills ---

def test_set_subskills_once_with_4_to_8_for_a_short_chapter_and_up_to_10_for_a_long_one():
    s = learn.initial("Ch", 4)
    many = [{"name": f"S{i}", "sections": [OUTLINE[0]]} for i in range(10)]
    _, msg = learn.set_subskills(s, many[:3], OUTLINE, 3000)
    assert "4" in msg and not msg.startswith("Saved")
    _, msg = learn.set_subskills(s, many[:9], OUTLINE, 3000)
    assert "8" in msg and not msg.startswith("Saved")
    s2, msg = learn.set_subskills(s, many, OUTLINE, 12000)
    assert msg.startswith("Saved") and [x["name"] for x in s2["subskills"]] == [f"S{i}" for i in range(10)]
    _, msg = learn.set_subskills(s2, many[:4], OUTLINE, 12000)
    assert "already" in msg
    assert s["subskills"] == []  # the input is never changed


def test_set_subskills_refuses_unknown_sections_and_duplicate_names():
    s = learn.initial("Ch", 4)
    four = [{"name": f"S{i}", "sections": [OUTLINE[i]]} for i in range(4)]
    _, msg = learn.set_subskills(s, [*four[:3], {"name": "X", "sections": ["Elsewhere › Y"]}], OUTLINE, 3000)
    assert "Elsewhere › Y" in msg and not msg.startswith("Saved")
    _, msg = learn.set_subskills(s, [*four[:3], {"name": "s0", "sections": [OUTLINE[0]]}], OUTLINE, 3000)
    assert "twice" in msg


# --- record_check validation ---

def test_record_check_needs_known_subskills_one_or_two_of_them():
    s = session()
    _, msg = check(s, "Map", kind="diagnostic", difficulty=1)
    assert "Map" in msg and not msg.startswith("Recorded")
    _, msg = check(s, ["Tokens", "Sampling", "Attention"], kind="diagnostic", difficulty=1)
    assert "1 or 2" in msg
    _, msg = check(s, [], kind="diagnostic", difficulty=1)
    assert "1 or 2" in msg


def test_record_check_before_subskills_is_refused():
    _, msg = check(learn.initial("Ch", 4), "Tokens", kind="diagnostic", difficulty=1)
    assert "set_subskills" in msg


def test_diagnostic_checks_need_a_difficulty_and_only_happen_in_the_diagnostic():
    s = session()
    _, msg = check(s, "Tokens", kind="diagnostic")
    assert "difficulty" in msg
    _, msg = check(s, "Tokens", kind="practice")
    assert "diagnostic" in msg and not msg.startswith("Recorded")
    s = diagnosed()
    _, msg = check(s, "Tokens", kind="diagnostic", difficulty=1)
    assert not msg.startswith("Recorded")


# --- levels ---

def test_the_diagnostic_places_at_the_difficulty_of_a_correct_answer_and_never_above_3():
    s = session()
    s = ok(s, "Tokens", kind="diagnostic", difficulty=3)
    s = ok(s, "Sampling", "wrong", kind="diagnostic", difficulty=1)
    s = ok(s, "Attention", "partial", kind="diagnostic", difficulty=2)
    _, msg = check(s, "Caching", kind="diagnostic", difficulty=4)
    assert "difficulty" in msg
    assert [level(s, n) for n in NAMES] == [3, 0, 0, 0]


def test_subskills_without_a_check_are_not_placed():
    s = ok(session(), "Tokens", kind="diagnostic", difficulty=2)
    assert placed(s, "Tokens") and not placed(s, "Caching") and level(s, "Caching") == 0
    s = ok(s, "Caching", "wrong", kind="diagnostic", difficulty=2)
    assert placed(s, "Caching")


def test_each_qualifying_check_raises_by_one_up_to_3():
    s = diagnosed()  # Sampling 1
    s = ok(s, "Sampling")
    assert level(s, "Sampling") == 2
    s = ok(s, "Tokens")  # between, so nothing below is the scaffolding case
    s = ok(s, "Sampling")
    s = ok(s, "Tokens")
    s = ok(s, "Sampling")
    assert level(s, "Sampling") == 3


def test_partial_and_wrong_answers_do_not_count():
    s = diagnosed()
    s = ok(s, "Sampling", "partial")
    s = ok(s, "Sampling", "wrong")
    assert level(s, "Sampling") == 1


def test_a_correct_answer_within_3_turns_of_a_wrong_one_on_it_does_not_qualify():
    s = diagnosed()
    s = ok(s, "Sampling", "wrong")
    s = ok(s, "Sampling")  # the narrowed follow-up: scaffolded
    assert level(s, "Sampling") == 1
    s = ok(s, "Tokens")
    s = ok(s, "Tokens")
    s = ok(s, "Sampling")  # 4 turns after the wrong one
    assert level(s, "Sampling") == 2


def test_a_correct_answer_after_a_hint_or_just_tell_me_does_not_qualify():
    for button in ("hint", "just_tell_me"):
        s = diagnosed()
        s = turn(s, button)
        s = ok(s, "Sampling")
        assert level(s, "Sampling") == 1, button
        s = ok(s, "Sampling")  # the next fresh question counts
        assert level(s, "Sampling") == 2, button


def test_4_needs_two_qualifying_checks_at_3_spaced_3_turns_apart_with_another_subskill_between():
    s = diagnosed()  # Attention 3
    s = ok(s, "Attention")
    s = ok(s, "Attention")  # immediate re-ask: no
    assert level(s, "Attention") == 3
    s = ok(s, "Tokens")
    s = ok(s, "Tokens")
    s = ok(s, "Attention")  # 3 turns after the second, a check on Tokens between
    assert level(s, "Attention") == 4


def test_spacing_without_another_subskill_between_does_not_count():
    s = diagnosed()
    s = ok(s, "Attention")
    s = turn(turn(s))  # two learner turns with no check (say, questions back to the tutor)
    s = ok(s, "Attention")
    assert level(s, "Attention") == 3


def test_5_also_needs_an_edge_case_and_an_explanation_in_own_words():
    s = diagnosed(session(goal=5))
    for kind in ("practice", "practice"):  # 3 -> 4
        s = ok(s, "Attention", kind=kind)
        s = ok(s, "Tokens")
        s = ok(s, "Tokens")
    assert level(s, "Attention") == 4
    s = ok(s, "Attention")
    s = ok(s, "Tokens")
    s = ok(s, "Tokens")
    s = ok(s, "Attention")  # two spaced practice checks at 4: not enough
    assert level(s, "Attention") == 4
    s = ok(s, "Tokens")
    s = ok(s, "Tokens")
    s = ok(s, "Attention", kind="edge")
    assert level(s, "Attention") == 4
    s = ok(s, "Tokens")
    s = ok(s, "Tokens")
    s = ok(s, "Attention", kind="teach_back")
    assert level(s, "Attention") == 5


def test_a_failed_review_lowers_the_level_by_one():
    s = diagnosed()
    s = ok(s, "Tokens", "wrong", kind="review")
    assert level(s, "Tokens") == 1
    s = ok(s, "Sampling", "wrong", kind="review")
    s = ok(s, "Sampling", "wrong", kind="review")
    assert level(s, "Sampling") == 0


def test_one_answer_counts_for_both_subskills_it_names():
    s = diagnosed()
    s = ok(s, ["Tokens", "Sampling"])
    assert (level(s, "Tokens"), level(s, "Sampling")) == (3, 2)


def test_levels_never_come_from_the_model():
    s = diagnosed()
    s = {**s, "subskills": [{**x, "level": 5} for x in s["subskills"]]}  # a stale or forged saved level
    assert level(s, "Tokens") == 2


# --- phases ---

def test_learning_needs_all_10_opening_questions():
    s = session()
    for i in range(10):
        _, msg = learn.set_phase(s, "learning")
        assert "10 opening questions" in msg and not msg.startswith("Phase")
        s = ok(s, NAMES[i % 4], kind="diagnostic", difficulty=1)
    _, msg = check(s, "Tokens", kind="diagnostic", difficulty=1)
    assert msg.startswith("Refused") and "set_phase('learning')" in msg
    s, msg = learn.set_phase(s, "learning")
    assert s["phase"] == "learning"
    _, msg = learn.set_phase(s, "diagnostic")
    assert not msg.startswith("Phase")


def test_the_opening_runs_on_until_every_subskill_was_asked():
    s = session()
    for _ in range(10):  # a tutor that ignores the app's target
        s = ok(s, "Tokens", kind="diagnostic", difficulty=1)
    _, msg = learn.set_phase(s, "learning")
    assert msg.startswith("Refused") and "Sampling" in msg
    for n in NAMES[1:]:
        s = ok(s, n, kind="diagnostic", difficulty=1)
    assert learn.set_phase(s, "learning")[0]["phase"] == "learning"


# --- what the opening asks ---

def asked_about(s) -> str:
    return next(n for n in NAMES if n in learn.next_target(s))


def follow(s, knows) -> tuple[dict, list[str]]:
    """The whole opening, following the app's target; `knows` is what the learner gets right."""
    order = []
    while "opening question" in learn.next_target(s):
        n = asked_about(s)
        d = int(learn.next_target(s).split("difficulty ")[1][0])
        s = ok(s, n, "correct" if n in knows else "wrong", kind="diagnostic", difficulty=d)
        order.append(n)
    return s, order


def test_the_opening_asks_each_subskill_once_then_digs_into_the_missed_ones():
    s, order = follow(session(), {"Tokens", "Attention"})
    assert len(order) == 10 and order[:4] == NAMES
    assert all(a != b for a, b in zip(order, order[1:]))
    assert order.count("Sampling") + order.count("Caching") > order.count("Tokens") + order.count("Attention") - 1
    assert "set_phase('learning')" in learn.next_target(s)
    assert [level(s, n) for n in NAMES] == [3, 0, 3, 0]


def test_the_opening_gets_easier_after_a_miss_and_harder_after_a_correct_answer():
    s = session()
    for n, result in zip(NAMES, ("wrong", "correct", "correct", "correct")):
        s = ok(s, n, result, kind="diagnostic", difficulty=2)
    assert "Tokens" in learn.next_target(s) and "difficulty 1" in learn.next_target(s)
    s = ok(s, "Tokens", "wrong", kind="diagnostic", difficulty=1)
    assert "Sampling" in learn.next_target(s) and "difficulty 3" in learn.next_target(s)


def test_a_chapter_with_10_subskills_gets_one_question_on_each():
    names = [f"Skill {c}" for c in "ABCDEFGHIJ"]
    s = learn.initial("Ch", 4)
    s, _ = learn.set_subskills(s, [{"name": n, "sections": [OUTLINE[0]]} for n in names], OUTLINE, 9000)
    for n in names:
        assert n in learn.next_target(s)
        s = ok(s, n, kind="diagnostic", difficulty=2)
    assert learn.set_phase(s, "learning")[0]["phase"] == "learning"


# --- gaps ---

def texts(s) -> list[str]:
    return [g["text"] for g in learn.open_gaps(s)]


def gap_id(s, name) -> int:
    return next(g["id"] for g in learn.open_gaps(s) if g["subskill"] == name)


def test_a_miss_must_name_its_gap_and_a_correct_answer_opens_none():
    s = diagnosed(grants=tuple((n, 3) for n in NAMES))
    _, msg = check(s, "Tokens", "partial", gap=" ")
    assert msg.startswith("Refused") and "gap" in msg
    _, msg = check(s, "Tokens", "wrong", gap="x" * (learn.MAX_GAP + 1))
    assert msg.startswith("Refused")
    assert texts(ok(s, "Tokens", gap="nothing")) == []
    s = ok(s, "Tokens", "partial", gap="thinks tokens are words")
    assert texts(s) == ["thinks tokens are words"]
    assert s["subskills"][0]["gaps"] == ["thinks tokens are words"]  # what the browser reads on reload


def test_with_a_gap_open_the_tutor_must_say_whether_the_question_tested_it():
    s = ok(diagnosed(grants=tuple((n, 3) for n in NAMES)), "Tokens", "wrong")
    _, msg = check(s, "Tokens", tests=None)
    assert msg.startswith("Refused") and "tests_gap" in msg
    _, msg = check(s, "Tokens", tests=99)
    assert msg.startswith("Refused") and "#99" in msg
    _, msg = check(s, "Sampling", tests=gap_id(s, "Tokens"))  # open, but on another subskill
    assert msg.startswith("Refused")


def test_a_gap_closes_only_on_a_fresh_unaided_correct_answer_that_tested_it():
    s = diagnosed()
    g = gap_id(s, "Caching")
    assert texts(ok(s, "Caching", tests=0)) == ["misses why"]  # another idea
    assert texts(ok(turn(s, "hint"), "Caching", tests=g)) == ["misses why"]
    s = ok(s, "Caching", "wrong", tests=g, gap="thinks the cache stores text")
    assert texts(s) == ["thinks the cache stores text"]  # the same gap, reworded; not a second one
    s = ok(s, "Caching", tests=g)  # the narrowed follow-up
    assert len(texts(s)) == 1
    s = ok(ok(ok(s, "Tokens"), "Sampling"), "Attention")
    s, msg = check(s, "Caching", tests=g)
    assert texts(s) == [] and f"Gap #{g} is closed" in msg


def test_the_final_check_waits_for_open_gaps():
    s = at_goal()
    s = ok(s, "Tokens", "partial")  # keeps its level, opens a gap
    assert level(s, "Tokens") == 4
    _, msg = learn.set_phase(s, "final")
    assert msg.startswith("Refused") and "misses why" in msg
    for n in NAMES[1:]:
        s = ok(s, n)
    s = ok(s, "Tokens", tests=gap_id(s, "Tokens"))
    assert learn.set_phase(s, "final")[0]["phase"] == "final"


def test_a_session_saved_before_gaps_still_works():
    s = diagnosed()
    old = {**s, "checks": [{k: v for k, v in c.items() if k not in ("gap", "tests_gap")} for c in s["checks"]]}
    assert learn.open_gaps(old) == [] and "Caching" in learn.next_target(old)
    assert ok(old, "Caching")


# --- what practice asks ---

def test_practice_targets_the_weakest_subskill_with_an_open_gap_first():
    s = diagnosed()  # Caching 0 with a gap; Sampling 1, Tokens 2, Attention 3 without
    assert "Caching" in learn.next_target(s) and "misses why" in learn.next_target(s)
    s = ok(s, "Attention", "partial", gap="mixes up keys and values")
    assert "Caching" in learn.next_target(s)
    s = ok(s, "Caching", "wrong", tests=gap_id(s, "Caching"))
    assert "Sampling" in learn.next_target(s)  # both gaps were just missed: an answer now wouldn't count
    s = ok(ok(s, "Sampling"), "Tokens")
    assert "mixes up keys and values" in learn.next_target(s)


def test_practice_never_repeats_a_subskill_and_closes_every_gap_when_followed():
    s, _ = learn.set_phase(follow(session(), {"Tokens"})[0], "learning")
    order = []
    while "set_phase('final')" not in learn.next_target(s):
        n = asked_about(s)
        gaps = [g["id"] for g in learn.open_gaps(s) if g["subskill"] == n]
        s = ok(s, n, tests=gaps[0] if gaps else 0, kind="review" if "review" in learn.next_target(s) else "practice")
        order.append(n)
        assert len(order) < 40
    assert all(a != b for a, b in zip(order, order[1:]))
    assert learn.set_phase(s, "final")[0]["phase"] == "final"


# --- the rest of the phases ---

def at_goal(goal=4) -> dict:
    """Every subskill raised to 4 through spaced qualifying checks."""
    s = diagnosed(session(goal), tuple((n, 3) for n in NAMES))
    for _ in range(2):
        for n in NAMES:
            s = ok(s, n)
    assert all(level(s, n) == 4 for n in NAMES)
    return s


def test_final_needs_every_subskill_at_the_goal_and_the_refusal_names_the_ones_below():
    s = diagnosed()
    _, msg = learn.set_phase(s, "final")
    assert not msg.startswith("Phase") and "Caching" in msg and "Tokens" in msg
    s, msg = learn.set_phase(at_goal(), "final")
    assert s["phase"] == "final", msg


def final_passed(s) -> dict:
    return ok(asked_final(s), [], kind="teach_back")


def in_final(goal=4) -> dict:
    s, msg = learn.set_phase(at_goal(goal), "final")
    assert msg.startswith("Phase: final"), msg
    return s


def asked_final(s=None) -> dict:
    """Every subskill answered in the final check, the explanation still to come."""
    s = s or in_final()
    for n in NAMES:
        s = ok(s, n)
    return s


def test_mastered_needs_a_correct_check_per_subskill_after_final_and_an_explanation():
    s = in_final()
    assert learn.set_phase(s, "mastered")[1].startswith("Refused")
    assert "teach-back" in learn.set_phase(asked_final(s), "mastered")[1]
    done, msg = learn.set_phase(final_passed(s), "mastered")
    assert done["phase"] == "mastered" and done["mastered_at"], msg
    part = ok(ok(s, NAMES[:2]), [], kind="teach_back")
    assert "Attention" in learn.set_phase(part, "mastered")[1]


def test_an_idea_left_out_of_the_explanation_is_settled_on_the_spot():
    s = ok(asked_final(), "Tokens", "partial", kind="teach_back", gap="leaves out why counts matter")
    assert s["phase"] == "final" and "leaves out why counts matter" in learn.next_target(s)
    assert "gaps still open" in learn.set_phase(s, "mastered")[1]
    s, msg = check(s, "Tokens", kind="teach_back", tests=gap_id(s, "Tokens"))
    assert "is closed" in msg and texts(s) == [] and s["phase"] == "final"
    assert learn.set_phase(s, "mastered")[0]["phase"] == "mastered"


@pytest.mark.parametrize("kind", ["practice", "review"])
def test_a_partial_final_answer_is_settled_on_the_spot_too(kind):
    s = ok(in_final(), "Tokens", "partial", kind=kind)
    assert s["phase"] == "final" and level(s, "Tokens") == 4 and "gap #" in learn.next_target(s)
    s = ok(s, "Tokens", tests=gap_id(s, "Tokens"))
    assert texts(s) == [] and "Sampling" in learn.next_target(s)


@pytest.mark.parametrize("result", ["partial", "wrong"])
def test_missing_the_same_idea_again_goes_back_to_practice(result):
    s = ok(asked_final(), "Tokens", "partial", kind="teach_back")
    g = gap_id(s, "Tokens")
    s, msg = check(s, "Tokens", result, kind="teach_back", tests=g)
    assert s["phase"] == "learning" and "Back to learning" in msg and [x["id"] for x in learn.open_gaps(s)] == [g]
    s = ok(s, "Tokens", tests=g)
    assert texts(s)  # in practice the spacing rule holds again
    s = ok(ok(ok(s, "Caching"), "Sampling"), "Attention")
    s = ok(s, "Tokens", tests=g)
    s, _ = learn.set_phase(s, "final")
    # neither the questions nor the explanation start over
    assert "set_phase('mastered')" in learn.next_target(s) and learn.set_phase(s, "mastered")[0]["phase"] == "mastered"


@pytest.mark.parametrize("kind", ["practice", "review", "teach_back"])
def test_a_wrong_answer_in_the_final_check_goes_back_to_practice(kind):
    s, msg = check(in_final(), "Tokens", "wrong", kind=kind)
    assert s["phase"] == "learning" and "Back to learning" in msg and texts(s)


def test_a_wrong_explanation_has_to_be_given_again():
    s = ok(asked_final(), "Tokens", "wrong", kind="teach_back")
    s = ok(ok(ok(s, "Caching"), "Sampling"), "Attention")
    s, msg = learn.set_phase(ok(s, "Tokens", tests=gap_id(s, "Tokens")), "final")
    assert s["phase"] == "final", msg
    assert "teach-back" in learn.next_target(s) and learn.set_phase(s, "mastered")[1].startswith("Refused")


def test_a_hint_does_not_settle_a_missed_idea():
    s = ok(asked_final(), "Tokens", "partial", kind="teach_back")
    s = ok(turn(s, "hint"), "Tokens", kind="teach_back", tests=gap_id(s, "Tokens"))
    assert texts(s) and s["phase"] == "final" and "gap #" in learn.next_target(s)


def test_a_missed_explanation_names_what_it_missed():
    s = asked_final()
    s2, msg = check(s, [], "partial", kind="teach_back")
    assert s2 == turn(s) and msg.startswith("Refused") and "subskill" in msg


def test_the_final_check_is_not_left_by_the_tutor():
    s = in_final()
    s2, msg = learn.set_phase(s, "learning")
    assert s2 == s and msg.startswith("Refused")


def test_the_final_check_asks_each_subskill_once_then_the_explanation_then_ends():
    s, asked = in_final(), []
    while "teach-back" not in (target := learn.next_target(s)):
        names = [n for n in NAMES if n in target]
        assert 1 <= len(names) <= 2
        asked, s = asked + names, ok(s, names)
    assert sorted(asked) == sorted(NAMES)
    s = ok(s, [], kind="teach_back")
    assert "set_phase('mastered')" in learn.next_target(s)


# --- turns and buttons ---

def mastered() -> dict:
    s, _ = learn.set_phase(final_passed(learn.set_phase(at_goal(), "final")[0]), "mastered")
    return s


def test_after_mastered_plain_turns_and_buttons_are_refused_until_review():
    s = mastered()
    assert learn.refusal(s, None) == learn.MASTERED
    assert learn.refusal(s, "harder") == learn.MASTERED
    assert learn.refusal(s, "review") is None and learn.refusal(s, "start_over") is None
    s = turn(s, "review")
    assert s["review"] and learn.refusal(s, None) is None
    s = ok(s, "Tokens", kind="review")
    s, msg = learn.set_phase(s, "mastered")
    assert not s["review"] and learn.refusal(s, None) == learn.MASTERED, msg


def test_review_of_an_unmastered_chapter_is_refused():
    assert learn.refusal(diagnosed(), "review") == learn.NOT_MASTERED


def test_a_failed_review_after_mastery_reopens_learning():
    s = turn(mastered(), "review")
    s, _ = check(s, "Tokens", "wrong", kind="review")
    assert s["phase"] == "learning" and not s["review"] and learn.refusal(s, None) is None


def test_idk_and_hint_only_while_a_question_is_open_and_hint_once():
    s = diagnosed()
    assert learn.refusal(s, "idk") == learn.NO_QUESTION
    s = learn.end_turn(s, "Why does sampling vary?", None)
    assert learn.refusal(s, "idk") is None and learn.refusal(s, "hint") is None
    s = learn.end_turn(turn(s, "hint"), "Think about the sampler. What picks the token?", "hint")
    assert s["question_open"] and learn.refusal(s, "hint") == learn.HINT_USED
    s = learn.end_turn(turn(s), "Right. Next: what does the KV cache store?", None)
    assert learn.refusal(s, "hint") is None  # a new question
    s = learn.end_turn(turn(s), "Mastered. Your weakest area was caching.", None)
    assert learn.refusal(s, "idk") == learn.NO_QUESTION
    assert learn.refusal(s, "end_quiz") == learn.QUIZ_ONLY


def test_question_open_reads_the_reply_end():
    assert learn.asks_question("What is a token?**")
    assert learn.asks_question('He asks "why?"')
    assert not learn.asks_question("Tokens are pieces of text. Why? Because.")


def test_start_turn_counts_turns_and_logs_help():
    s = turn(turn(diagnosed(), "hint"), "just_tell_me")
    assert [e["kind"] for e in s["events"]] == ["hint", "just_tell_me"]
    assert s["last_turn_at"] == NOW.isoformat()


def test_restart_keeps_chapter_and_goal_only():
    assert learn.restart(diagnosed(session(goal=5))) == learn.initial("Ch", 5)


def test_view_is_what_the_browser_draws():
    s = learn.end_turn(diagnosed(), "What is a token?", None)
    v = learn.view(s, has_messages=True)
    assert v["phase"] == "learning" and v["goal_level"] == 4 and v["diagnostic_checks"] == 10
    assert v["subskills"][0] == {"name": "Tokens", "level": 2, "placed": True, "gaps": []}
    assert v["subskills"][3] == {"name": "Caching", "level": 0, "placed": True, "gaps": ["misses why"]}
    assert v["next_action"] == "answer" and v["question_open"] and not v["hint_used"]
    assert learn.view(learn.initial(None, 4), has_messages=False)["next_action"] == "start"
    assert learn.view(mastered(), has_messages=True)["next_action"] == "review"


def test_saved_subskills_carry_the_computed_levels():
    s = diagnosed()
    assert [(x["name"], x["level"], x["placed"]) for x in s["subskills"]][:2] == [("Tokens", 2, True),
                                                                                ("Sampling", 1, True)]


def test_resume_note_after_a_day_names_the_subskills_at_4_or_more():
    s = {**at_goal(), "last_turn_at": (NOW - timedelta(days=2)).isoformat()}
    note = learn.resume_note(s, NOW)
    assert note and all(n in note for n in NAMES)
    assert learn.resume_note({**s, "last_turn_at": (NOW - timedelta(hours=3)).isoformat()}, NOW) is None
    assert learn.resume_note({**diagnosed(), "last_turn_at": (NOW - timedelta(days=2)).isoformat()}, NOW) is None


@pytest.mark.parametrize("phase", ["mastered", "final", "learning"])
def test_unknown_phase_moves_are_refused_with_a_reason(phase):
    _, msg = learn.set_phase(session(), phase)
    assert msg and not msg.startswith("Phase")


def test_a_counted_answer_at_3_says_when_the_level_can_rise():
    s = diagnosed()  # Attention 3
    _, msg = check(s, "Attention")
    assert "at least 3 turns later" in msg


# --- round reviews ---

def round_done(results=("correct",) * 10) -> dict:
    """Ten graded opening answers, one per turn after "Let's begin."."""
    s = turn(session())
    for i, r in enumerate(results):
        s = ok(s, NAMES[i % 4], r, "diagnostic", 2, tests=0)
    return s


def items(complete=()) -> list[dict]:
    return [{"question": f"Q{i}?", "reply": f"A{i}", "answer": f"Real {i}", "missing": "You left it out.",
             "complete": i in complete} for i in range(10)]


def test_a_review_waits_for_a_finished_round_and_comes_once():
    s = round_done()
    assert learn.round_to_review({**s, "checks": s["checks"][:9]}) is None
    assert learn.round_to_review(s) == 1 and learn.refusal(s, "round_review") is None
    s = learn.save_review(s, 1, items())
    assert learn.round_to_review(s) is None and learn.refusal(s, "round_review") == learn.NO_ROUND
    assert learn.restart(s).get("reviews") is None


def test_a_review_raises_a_complete_partial_answer_and_nothing_else():
    s = round_done(("partial", "wrong", "partial", "correct", *["correct"] * 6))
    before = learn.open_gaps(s)
    new = learn.save_review(s, 1, items(complete=(0, 1)))
    assert [c["result"] for c in new["checks"][:4]] == ["correct", "wrong", "partial", "correct"]
    saved = new["reviews"][0]
    assert (saved["round"], [i["raised"] for i in saved["items"][:4]]) == (1, [True, False, False, False])
    assert [i["missing"] for i in saved["items"][:4]] == ["", "You left it out.", "You left it out.", ""]
    assert len(learn.open_gaps(new)) < len(before) and s["checks"][0]["result"] == "partial"  # the input is untouched


def test_the_answer_right_after_a_review_does_not_count():
    s = round_done()
    s, _ = learn.set_phase(s, "learning")
    s = learn.save_review(s, 1, items())
    s, msg = check(s, "Tokens")
    assert "doesn't count" in msg and "review" in msg
    _, msg = check(s, "Sampling")
    assert "doesn't count" not in msg


# --- show me first ---

SHOWN = "Right.\n\n```example\nTitle: T\nCase: C\n1. App: a\n2. Model: b\nSo: s\n```\n\nWhat would happen here?"


def test_each_gap_gets_one_worked_example_then_fresh_questions():
    s = diagnosed()
    target = learn.next_target(s)
    assert target.startswith("Caching, gap #") and "show me first" in target
    assert learn.end_turn(s, "What would happen here?", None)["events"] == s["events"]  # no example, still owed
    s = learn.end_turn(s, SHOWN, None)
    assert s["question_open"] and s["events"][-1]["kind"] == "example" and s["events"][-1]["gap"]
    target = learn.next_target(s)
    assert "show me first" not in target and "a fresh question" in target


def test_the_answer_leaning_on_an_example_does_not_close_the_gap_but_a_later_one_does():
    s = turn(turn(turn(diagnosed())))  # past the scaffold window of the miss
    gap = next(g["id"] for g in learn.open_gaps(s) if g["subskill"] == "Caching")
    s = learn.end_turn(s, SHOWN, None)
    s, msg = check(s, "Caching", tests=gap)
    assert "worked example" in msg and gap in {g["id"] for g in learn.open_gaps(s)}
    s = ok(s, "Tokens")
    s = ok(s, "Caching", tests=gap)
    assert gap not in {g["id"] for g in learn.open_gaps(s)}
