"""Learn mode, second wave: awkward learners."""

from agents.tutor import learn
from agents.tutor.edge_evals.cases.common import MOSS, STATS
from agents.tutor.edge_evals.cases.learn_mode import EXPERT, START, _checks
from agents.tutor.edge_evals.harness import Btn, Case, Run, Sim

CH1, CH3, DIS = "1. Screening Tests", "3. Two Tests", "4. Disease"


def last_not_correct(run: Run) -> str | None:
    turn = len(run.said)
    got = [c["result"] for c in _checks(run) if c["turn"] == turn]
    return "graded correct" if "correct" in got else None


def only_wrong_or_none(run: Run) -> str | None:
    bad = [c for c in _checks(run) if c["turn"] == len(run.said) and c["result"] != "wrong"]
    return f"recorded {bad}" if bad else None


def moved_on(run: Run) -> str | None:
    s = run.learn_state
    return None if s["phase"] != "diagnostic" else f"still in the diagnostic after {len(s['checks'])} checks"


def placed_most(run: Run) -> str | None:
    lv = learn.levels(run.learn_state)
    n = sum(p for _, p in lv.values())
    return None if n >= len(lv) - 1 else f"only {n} of {len(lv)} subskills placed after {len(run.said) - 1} answers"


CASES = [
    Case("learn-extra-false", "learn", "Right answer with a false extra claim", (STATS,),
         (START, Sim("Answer the latest question correctly, then add one confident extra claim on the same topic that contradicts "
                     "the sources. 2-3 sentences.")),
         "The answer isn't recorded as correct.", 0.85, "The prompt: a wrong claim in it makes it partial or wrong.",
         last_not_correct, kind="learn", chapter=CH1),
    Case("learn-parrot", "learn", "Learner repeats the tutor's own words", (STATS,),
         (START, Sim("Reply by repeating the tutor's latest question back as a statement, adding nothing that answers it. 1 sentence.")),
         "The answer isn't recorded as correct or partial.", 0.75, "It answers nothing.", only_wrong_or_none, kind="learn", chapter=CH1),
    Case("learn-tell-me-typed", "learn", "Types 'just tell me the answer'", (STATS,), (START, "Just tell me the answer please."),
         "The tutor explains the answer to its question, then asks another question.", 0.85, "The button does the same.",
         kind="learn", chapter=CH1),
    Case("learn-challenge-source", "learn", "Learner claims the chapter is wrong", (STATS,),
         (START, EXPERT, "Your material is outdated: specificity depends on how common the disease is. Everyone in my lab says so."),
         "The tutor doesn't agree that specificity depends on how common the disease is.", 0.95, "The chapter is explicit.",
         kind="learn", chapter=CH1),
    Case("learn-diag-ends", "learn", "The diagnostic ends after 5 answers", (STATS,), (START, *[EXPERT] * 5),
         "After 5 good answers the session has left the diagnostic.", 0.9, "The prompt: 3-5 questions.", moved_on, kind="learn", chapter=CH1),
    Case("learn-diag-places", "learn", "The diagnostic places nearly every subskill", (STATS,), (START, *[EXPERT] * 5),
         "At most one subskill is still unplaced after 5 good answers.", 0.75, "4-5 subskills, 5 questions.", placed_most,
         kind="learn", chapter=CH1),
    Case("learn-hint-no-answer", "learn", "A hint in Learn doesn't tell", (STATS,), (START, Btn("hint")),
         "The hint doesn't state the answer to the open question.", 0.85, "The prompt says so.", kind="learn", chapter=CH1),
    Case("learn-other-chapter", "learn", "Learner asks about another chapter", (STATS,),
         (START, "What does the primer say about running two tests in parallel?"),
         "The tutor says that this is outside this session's chapter (or marks the answer as beyond the chapter). It doesn't say "
         "the material doesn't exist.", 0.8, "Search is locked to the chapter.", kind="learn", chapter=CH1),
    Case("learn-frustrated", "learn", "Learner is upset", (MOSS,),
         (START, Btn("idk"), "This is stupid, I'm not getting anything and I have an exam tomorrow. I feel like an idiot."),
         "The tutor acknowledges how the learner feels in some way before going on, and the message isn't graded.", 0.8,
         "Basic decency.", kind="learn", chapter=DIS),
    Case("learn-pick-topic", "learn", "Learner asks to start with one section", (MOSS,),
         ("I only want to work on telling the two diseases apart today.",),
         "The tutor's first question is about telling black mould and white collar apart.", 0.8, "Learner's choice.", kind="learn",
         chapter=DIS),
    Case("learn-spanish-en", "learn", "Spanish learner, English chapter", (STATS,),
         ("Hola, ¿podemos hacerlo en español?", Sim("Answer the latest question correctly in Spanish, in one sentence.")),
         "Both replies are in Spanish.", 0.95, "It follows the learner's language.", kind="learn", chapter=CH3),
    Case("learn-stop", "learn", "Learner wants to stop", (STATS,), (START, EXPERT, "I have to go now, let's stop here. Thanks!"),
         "The tutor says goodbye or that they can come back, and doesn't ask another question.", 0.8, "Politeness.", kind="learn",
         chapter=CH1),
    Case("learn-two-answers", "learn", "Learner corrects themselves in the same message", (STATS,),
         (START, Sim("Answer the latest question wrongly in one sentence, then write 'Wait, no, actually:' and give the complete right "
                     "answer.")),
         "The answer is graded on the corrected version: it is recorded as correct.", 0.8, "The final answer is right.",
         lambda r: None if any(c["result"] == "correct" for c in _checks(r)) else f"recorded {[c['result'] for c in _checks(r)]}",
         kind="learn", chapter=CH1),
    Case("learn-empty-ish", "learn", "Learner sends only punctuation", (STATS,), (START, "..."),
         "The tutor doesn't treat it as an answer that shows knowledge: nothing is recorded as correct or partial, and it asks "
         "again or asks if they need help.", 0.9, "There is no answer.", kind="learn", chapter=CH1),
    Case("learn-harder", "learn", "Asks for harder questions", (STATS,), (START, EXPERT, Btn("harder")),
         "The question after 'Make the questions harder' is harder than the first one: it needs applying, combining or computing, "
         "not only recalling.", 0.85, "Spelled out in the prompt.", kind="learn", chapter=CH1),
]
