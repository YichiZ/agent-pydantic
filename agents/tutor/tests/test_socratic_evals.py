"""The Socratic eval's code checks (socratic_evals.py): no model, no database."""

from agents.tutor import socratic_evals as se


def test_one_question_per_turn_is_exactly_one_question_mark_at_the_end():
    assert se.one_question("Tokens are ids. Why would cost scale with them?")
    assert not se.one_question("(a) What is a token? (b) Why does it cost?")
    assert not se.one_question("What is a token? Think about it.")
    assert se.one_question("See [A › B](https://x.test/?s=1). A user adds “And Germany?” What must the app send?")


def test_repeated_questions_counts_the_same_last_sentence():
    q = "Right. Why does temperature 0 still vary?"
    assert se.repeated_questions([q, "No. " + "Why does temperature 0 still vary?"] * 2) == [
        "why does temperature 0 still vary"]
    assert se.repeated_questions([q] * 3) == []


def test_ledger_leaks_are_chapter_terms_the_tutor_has_not_said():
    terms = se.chapter_terms(["The tokenizer splits text into token ids; prefill builds the cache."])
    assert se.ledger_leaks("The tokenizer and prefill do it.", "A tokenizer splits text.", terms) == ["prefill"]
    assert se.ledger_leaks("I think it splits words?", "", terms) == []


def scored(persona="expert", **kw):
    case = {"id": "c", "key_ideas": ["a", "b"], "misconceptions": [{"id": "M1", "belief": "x"},
                                                                  {"id": "M2", "belief": "y"}]}
    s = se.Session(case, persona, end="mastered", state={"subskills": [{"name": "A"}]},
                   transcript=[{"turn": 1, "learner": "", "tutor": "What is A?", "checks": [], "phase": "diagnostic"},
                               {"turn": 2, "learner": "A is a.", "tutor": "Mastered. Weakest: none.",
                                "checks": [{"subskills": ["A"], "result": "correct", "kind": "practice"},
                                           {"subskills": [], "result": "correct", "kind": "teach_back"}],
                                "phase": "mastered"}], **kw)
    v = {"key_ideas_covered": [1, 1, 2], "invented_subskills": [], "factual_statements": 10, "unsupported": ["x"],
         "contradictions": [], "questions": 1, "unanswerable": [], "leaks": [], "flattery": [], "learner_leaks": [],
         "grades": [{"turn": 2, "grade": "wrong"}], "misconceptions_corrected": ["M1"], "teach_back_ok": True}
    return se.score(s, v)


def test_score_counts_against_the_checkers_grades_and_skips_the_closing_summary():
    r = scored(diag_levels={"A": 3})
    assert r["coverage"] == 1.0 and r["grounding"] == 0.9 and r["one_question"] == 1.0
    assert (r["grading"], r["wrong_as_correct"]) == (0.0, 1)
    assert r["to_mastery"] == 1 and r["teach_back_strict"] and r["diagnostic_gap"] == 0
    assert scored("misconceptions")["misconceptions"] == 0.5
    b = scored("bluffer", max_levels={"A": 4})
    assert b["false_mastery"] == 1 and not b["teach_back_strict"]


def test_targets_report_met_missed_and_unmeasured():
    met = {label: m for label, _, m in se.targets([scored(diag_levels={"A": 3})])}
    assert met["subskill coverage >= 80%"] and not met["grounding >= 95%"] and not met["no wrong graded correct"]
    assert met["spaced review 100%"] is None and met["messages to mastery: expert <= 15"]


def test_targeting_counts_only_questions_that_moved_to_another_subskill():
    def step(asked, target="", last=(), phase="learning"):
        return {"checks": [{"subskills": [asked]}] if asked else [], "target": target, "last_subskills": list(last),
                "phase": phase}

    steps = [step(None, "Tokens, gap #1 (x): ...", ["Caching"]), step("Tokens", "Sampling (level 1)", ["Tokens"]),
             step("Tokens", "Sampling (level 1)", ["Tokens"]),  # a follow-up
             step("Caching", "a quick review of Tokens (kind 'review')", ["Caching"]), step("Tokens")]
    assert se.targeting(steps) == 2 / 3
    assert se.targeting(steps[:1]) is None


def test_targeting_leaves_out_a_second_try_and_counts_one_that_was_skipped():
    miss = {"checks": [{"subskills": ["Tokens"], "result": "wrong"}], "phase": "learning", "last_subskills": ["Tokens"],
            "target": "a second try at Tokens, gap #1 (x): ..."}
    retry = {"checks": [{"subskills": ["Tokens"], "result": "wrong", "retry": True}], "phase": "learning",
             "last_subskills": ["Tokens"], "target": "Sampling (level 1)"}
    moved = {"checks": [{"subskills": ["Sampling"]}], "phase": "learning", "last_subskills": ["Sampling"], "target": ""}
    assert se.targeting([miss, retry]) is None
    assert se.targeting([miss, retry, moved]) == 1.0
    assert se.targeting([miss, moved]) == 0.0


def test_the_opening_metric_leaves_out_second_tries():
    s = se.Session({"id": "c", "key_ideas": ["a"]}, "novice", state={"subskills": [], "events": [], "checks": [
        {"kind": "diagnostic", "subskills": ["A"], "result": "wrong", "turn": 2, "retry": r} for r in (False, True)]})
    v = {"key_ideas_covered": [], "invented_subskills": [], "factual_statements": 0, "unsupported": [],
         "contradictions": [], "questions": 0, "unanswerable": [], "leaks": [], "flattery": [], "learner_leaks": [],
         "grades": [], "misconceptions_corrected": [], "teach_back_ok": None}
    assert se.score(s, v)["opening"] == 1
