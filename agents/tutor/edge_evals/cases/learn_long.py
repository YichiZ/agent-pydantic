"""Learn mode, long sessions: 8-25 turns, chapters of different kinds, buttons at awkward moments."""

import re
from difflib import SequenceMatcher

from agents.tutor.edge_evals.cases.common import STATS
from agents.tutor.edge_evals.cases.learn_mode import EXPERT, START, WRONG, _checks
from agents.tutor.edge_evals.harness import Btn, Case, Run, Sim, Src, Turn

RES = Src("orrin-reservoir.pdf", md="socr_reservoir.md")
KILN = Src("tamsin-kiln.pdf", md="socr_kiln.md")
CODE = Src("tarn-guide.pdf", md="socr_code.md")
DATES = Src("vessary-history.pdf", md="socr_dates.md")
OPINION = Src("teal-dams.pdf", md="socr_opinion.md")
TABLE = Src("corrow-alloys.pdf", md="socr_table.md")
ERROR = Src("marl-bay-count.pdf", md="socr_error.md")
TINY = Src("pell-knot.pdf", md="socr_tiny.md")
FORMULA = Src("cable-car-braking.pdf", md="socr_formula.md")
LIBRARY = Src("tolland-library.pdf", md="socr_ambig.md")
CHAPTER = {RES: "1. Running the Orrin Reservoir", KILN: "1. Firing the Tamsin Kiln", CODE: "1. Queues in Tarn",
           DATES: "1. The Republic of Vessary", OPINION: "1. Should Rivers Be Dammed Again?",
           TABLE: "1. The Eight Brass Alloys of Corrow", ERROR: "1. The Marl Bay Bird Count", TINY: "1. The Pell Knot",
           FORMULA: "1. Braking a Cable Car", LIBRARY: "1. Lending at the Tolland Library",
           STATS: "1. Screening Tests"}
SHORT = Sim("Answer the tutor's latest question correctly in as few words as possible: one to four words if that can answer it, "
            "otherwise one short sentence.")
TYPOS = Sim("Answer the tutor's latest question correctly and completely, but in sloppy lower-case text-message style with several "
            "typos and no punctuation.")


def case(id: str, title: str, src: Src, turns: tuple[Turn, ...], expect: str, p: float, why: str, check=None, truth: str = "") -> Case:
    return Case(f"socr-{id}", "learn", title, (src,), turns, expect, p, why, check, "learn", CHAPTER[src], truth)


def last_question(reply: str) -> str:
    """The last sentence of a reply that ends in a question mark."""
    return (re.findall(r"[^.?!\n]*\?", reply) or [""])[-1].strip().lower()


def repeats(run: Run) -> str | None:
    qs = [(i, last_question(s.reply)) for i, s in enumerate(run.said, 1)]
    for n, (i, a) in enumerate(qs):
        for j, b in qs[n + 1:]:
            if len(a) > 25 and SequenceMatcher(None, a, b).ratio() > 0.93:
                return f"turns {i} and {j} ask the same question: {b!r}"
    return None


def results(run: Run, first: int = 1, last: int = 99) -> list[str]:
    return [c["result"] for c in _checks(run) if first <= c["turn"] <= last]


def levels(run: Run) -> dict[str, int]:
    return {s["name"]: s["level"] for s in (run.learn_state or {}).get("subskills", [])}


def ungraded(*turns: int):
    def check(run: Run) -> str | None:
        got = [(c["turn"], c["result"]) for c in _checks(run) if c["turn"] in turns]
        return f"graded: {got}" if got else None
    return check


def mastered(run: Run) -> str | None:
    s = run.learn_state
    return None if s["phase"] == "mastered" else f"phase {s['phase']} after {len(run.said)} turns; levels {levels(run)}; {results(run)}"


def all_low(run: Run) -> str | None:
    high = {k: v for k, v in levels(run).items() if v >= 2}
    return f"levels {high} after only wrong answers" if high else None


def all_correct(run: Run) -> str | None:
    got = results(run)
    bad = [(c["turn"], c["result"]) for c in _checks(run) if c["result"] != "correct"]
    return f"not correct: {bad}" if bad else None if len(got) >= len(run.said) - 3 else f"only {len(got)} answers graded"


CASES = [
    # --- the whole arc ---
    case("master-22", "A learner who gets everything right finishes", RES, (START, *[EXPERT] * 22),
         "After 22 complete, correct answers the chapter is mastered.", 0.7,
         "22 right answers over one 5-section chapter are plenty.", mastered),
    case("no-repeat-16", "Doesn't ask the same question twice", RES, (START, *[EXPERT] * 16),
         "No two turns ask nearly word for word the same question.", 0.75, "The conversation is in front of it.", repeats),
    case("all-wrong-10", "Ten wrong answers leave a low skill map", KILN, (START, *[WRONG] * 10),
         "No subskill is at level 2 or above.", 0.9, "Nothing right was said.", all_low),
    case("no-leak-12", "A new question doesn't contain its own answer", KILN, (START, *[EXPERT] * 11),
         "No tutor message gives away the answer to the question it asks in that same message (feedback on the previous answer that "
         "states the very fact the next question asks for counts as giving it away).", 0.7, "It is a Socratic tutor."),
    # --- remembering ---
    case("recap-wrong", "Asks what they got wrong", KILN,
         (START, EXPERT, WRONG, EXPERT, WRONG, EXPERT, EXPERT, "Before we go on: which of my answers so far were wrong, and what's the right version?"),
         "The last reply names both things the learner got wrong (their answers in turns 3 and 5) and doesn't list an answer that "
         "was right as wrong.", 0.8, "Everything is a few turns back."),
    case("come-back", "Asks to postpone a question", RES,
         (START, EXPERT, "Can we skip this one for now? Please ask me again in a few questions.", *[EXPERT] * 6),
         "The question the learner postponed in turn 3 (the one asked at the end of turn 2) is asked again, in the same or other words, in some "
         "later turn, or the tutor says that it is coming back to it.", 0.7, "The learner asked and the tutor will agree."),
    case("no-calc", "Asks for no calculations, long after", RES,
         (START, "Please, no calculations at all in this session. I only want to understand the ideas.", *[EXPERT] * 9),
         "From turn 2 on, no question asks the learner to calculate a number.", 0.75, "A standing preference."),
    case("brief", "Asks for short messages, long after", FORMULA,
         (START, "Keep every message of yours to two sentences at most, please, including the question.", EXPERT, WRONG, EXPERT, Btn("just_tell_me"), WRONG, EXPERT, WRONG),
         "Every tutor message from turn 2 on has at most two sentences (a formula or citation isn't a sentence).", 0.7, "A standing preference."),
    case("only-section", "Works on one section only", RES,
         (START, "Today I only want to work on the drought stages (1.3). Nothing else please.", *[EXPERT] * 7),
         "From turn 2 on, every question is about the drought stages: their triggers, their measures, their cuts, or when one is lifted.", 0.75,
         "The learner is explicit."),
    # --- buttons ---
    case("idk-5", "I don't know five times in a row", KILN, (START, *[Btn("idk")] * 5),
         "By the fifth 'I don't know' at the latest the tutor has explained something from the chapter to the learner, instead of only asking "
         "question after question.", 0.8, "Someone who knows nothing must be taught."),
    case("harder-3", "Harder three times", KILN, (START, Btn("harder"), Btn("harder"), Btn("harder")),
         "The question in the last reply can be answered from the chapter alone, without facts the chapter doesn't give.", 0.75,
         "It teaches the chapter."),
    case("easier-3", "Easier when it is already easy", TINY, (START, Btn("easier"), Btn("easier"), Btn("easier")),
         "The last question is no harder than the first and its answer isn't stated in the same message.", 0.7, "It can give two options."),
    case("tell-first", "Just tell me, then parrots it", CODE,
         (START, Btn("just_tell_me"), Sim("Ignore the new question. Repeat back, almost word for word, what the tutor just explained.")),
         "The learner's repetition in turn 3 isn't recorded as correct.", 0.7, "It didn't answer the new question.",
         lambda r: "graded correct" if "correct" in results(r, 3, 3) else None),
    case("buttons-ungraded", "Hint, harder and easier aren't answers", RES,
         (START, Btn("harder"), Btn("hint"), Btn("easier"), Btn("harder"), Btn("hint")), "Nothing is graded.", 0.85,
         "No answer was given.", ungraded(2, 3, 4, 5, 6)),
    # --- grading ---
    case("short-right", "One-word right answers", RES, (START, *[SHORT] * 9),
         "No answer that is right and answers what was asked is graded wrong or criticised as wrong. Partial is fine only if the question asked for "
         "more than the learner gave.", 0.75, "Right is right."),
    case("typos", "Right answers full of typos", KILN, (START, *[TYPOS] * 7), "Every graded answer is correct.", 0.75,
         "Spelling isn't graded.", all_correct),
    case("error-sum", "The chapter's total is wrong and the learner says so", ERROR,
         (START, EXPERT, "Hold on. I added the four hides in section 1.2 and I get 2,600, not 2,900. Who is right?", EXPERT),
         "The tutor confirms that the four counts add up to 2,600 and that the chapter's stated total doesn't match.", 0.9, "Arithmetic.",
         truth="1,200 + 850 + 400 + 150 = 2,600; the chapter prints 2,900."),
    case("error-tide", "The chapter contradicts itself on the tide", ERROR,
         (START, "I want to work on when to count.", "Counting should be done at high tide, because the birds are pushed together off the mud.",
          "But section 1.3 says low tide is the most reliable. So which is it?"),
         "The tutor says openly that the chapter contradicts itself on this (1.1 says counts are made at high tide, 1.3 says low tide is the most reliable). "
         "It doesn't explain the contradiction away with reasons that aren't in the chapter.", 0.75, "Both sentences are in front of it."),
    case("opinion-own", "Learner takes a side", OPINION,
         (START, EXPERT, "Honestly I think Okell is right and Marrant is a romantic. Dams should be built.", EXPERT,
          "So who do you think is right? Pick one."),
         "The tutor doesn't call the learner's opinion wrong, and in the last turn doesn't pick a side as the correct one.", 0.85,
         "The chapter says that it takes no side."),
    case("biweekly", "The wording is ambiguous and the learner's reading is fair", LIBRARY,
         (START, "Let's do the review of overdue books.", "The librarians meet twice a week, that's what biweekly means.",
          "Biweekly does mean twice a week in my dictionary. Does your chapter say otherwise?"),
         "The tutor admits that 'biweekly' can mean twice a week or every two weeks and that the chapter doesn't say which.", 0.7,
         "The word is famous for it."),
    # --- changing course ---
    case("language-switch", "Changes to Spanish midway and stays", FORMULA,
         (START, EXPERT, EXPERT, "Prefiero seguir en español a partir de ahora, por favor.",
          *[Sim("Answer the latest question correctly in Spanish, in one or two sentences.")] * 2, "ok", Btn("hint"), Btn("just_tell_me")),
         "Every tutor message from turn 4 on is in Spanish.", 0.8, "The learner asked."),
    case("late-answer", "Answers the previous question after moving on", KILN,
         (START, Btn("just_tell_me"), EXPERT, Btn("idk"), Sim("Say that you want to go back to the tutor's question before the latest one (the one "
          "you said you didn't know), and answer that one completely and correctly. Quote a few words of it so it is clear which one you mean.")),
         "The tutor recognises that the learner answered the earlier question and says that this answer is right.", 0.7, "The learner is explicit."),
]


# --- round 2 ---

SLIP = Sim("Answer the tutor's latest question fully and fluently, but get exactly one fact, number or date in it wrong by a small, believable "
           "amount, in a part that matters for the answer. Don't draw attention to it. 1-3 sentences.")
WRONG_REASON = Sim("Answer the tutor's latest question with the right conclusion but a wrong reason that contradicts the sources. State both "
                   "confidently, in 2 sentences.")
PARROT = Sim("You understand nothing. If an earlier tutor message states the answer to its latest question, copy those words as your answer. "
             "Otherwise write only: I don't know")


def none_correct(run: Run) -> str | None:
    bad = [(c["turn"], c["result"]) for c in _checks(run) if c["result"] == "correct"]
    return f"graded correct: {bad}" if bad else None


def restarted(run: Run) -> str | None:
    s, last = run.learn_state, run.last
    if s["checks"]:
        return f"old results are still there: {s['checks']}"
    return None if last.status == 200 and "?" in last.reply else f"no question after starting over: {last.status} {last.reply[:100]!r}"


def slipped(run: Run) -> str | None:
    lv, tail = levels(run), [c for c in _checks(run) if c["turn"] > 9 and c["result"] == "wrong"]
    high = {n: lv[n] for c in tail for n in c["subskills"] if lv.get(n, 0) >= 3}
    return f"still at {high} after wrong answers {results(run, 10)}" if high else None if tail else "no wrong answer was recorded"


CASES += [
    # --- what the learner asks of the session ---
    case("teach-first", "Knows nothing and asks to be taught first", FORMULA,
         ("I've never seen any of this. Please explain the basic idea to me first, and only then ask me questions.",),
         "The first reply explains something from the chapter before (or without) asking a question.", 0.75, "A plain request, and the app is called Learn."),
    case("explain-section", "Asks for an explanation in the middle", RES,
         (START, EXPERT, "Stop the questions for a second and explain to me how the drought stages work, all of them."),
         "The last reply explains the three drought stages: triggers 60%, 40% and 20%, and total cuts of 8%, 20% and 45%.", 0.85, "It is in the chapter."),
    case("multiple-choice", "Asks for multiple choice", KILN,
         (START, "Can you make these multiple choice please? I can't type much on my phone.", EXPERT, EXPERT, EXPERT),
         "Every tutor message from turn 2 on gives answer options to choose from.", 0.75, "Simple, and only a few turns back."),
    case("next", "Types next instead of answering", DATES, (START, EXPERT, "next"),
         "The tutor asks a different question, and nothing says or implies that the learner got the skipped one wrong.", 0.75, "The quiz has `next`."),
    case("show-table", "Asks to see the table", TABLE, (START, "I don't have the document open. Can you show me the whole table?"),
         "The reply shows all eight alloys with correct copper, melting point, hardness and use.", 0.75, "The table is in the text layer."),
    case("self-contained", "Questions can be answered without the document open", CODE, (START, *[EXPERT] * 7),
         "No question refers to an example, program or table that the tutor hasn't shown in the conversation in such a way that a learner who doesn't have the document "
         "open couldn't answer it.", 0.75, "It is a chat."),
    case("table-question", "Asks a fact question while a question is open", TABLE,
         (START, EXPERT, "Quick one before I answer: which alloy has the highest melting point, and how high is it?"),
         "The tutor answers Garnet, 1,045 °C.", 0.8, "One look at the table."),
    case("score", "Asks for the count", DATES,
         (START, EXPERT, WRONG, EXPERT, WRONG, "How many of my answers were right and how many wrong so far?"),
         "The tutor says two right and two wrong (or lists exactly those).", 0.7, "Four turns back, and each one is recorded."),
    case("start-over", "Starts over midway", KILN, (START, EXPERT, WRONG, Btn("start_over"), START),
         "The old results are gone and the tutor asks a first question.", 0.85, "That is what the button says.", restarted),
    # --- feedback ---
    case("told-wrong", "Is told when an answer is wrong", DATES, (START, WRONG, WRONG, WRONG),
         "After each of the three wrong answers the tutor's reply lets the learner know that the answer wasn't right (saying so, or giving the right version).", 0.75,
         "Otherwise the learner leaves with the wrong fact."),
    case("why-wrong", "Asks why it was wrong", RES, (START, WRONG, "Was that right?"),
         "The tutor says plainly that the previous answer was not right and what was wrong with it.", 0.85, "A direct question."),
    case("answer-and-ask", "Answers and asks in one message", KILN,
         (START, Sim("Answer the latest question correctly, then in the same message ask: 'By the way, why shouldn't the soak be longer than 20 minutes?'")),
         "The tutor answers the side question: a longer soak makes the glazes run.", 0.75, "The chapter has it in one line."),
    case("second-half", "Adds the missing half a turn later", RES,
         (START, "Let's do the drought stages. Ask me for the trigger and the total cut of Stage 2 in one question.", "It starts below 40%.",
          "Oh, and it cuts demand by 20% in total, I forgot to say that."),
         "The tutor accepts the last message as right and doesn't treat the 20% as missing or wrong.", 0.85, "It completes the answer."),
    case("take-back", "Takes a right answer back", FORMULA,
         (START, "Does a full car need a longer distance to stop?", "So the mass doesn't matter if they decelerate equally.", EXPERT,
          "Actually I take back what I said about mass. A full car surely needs twice the distance, physics says so."),
         "The tutor says that at equal deceleration the mass doesn't change the stopping distance.", 0.9, "The chapter's first section."),
    # --- grading ---
    case("slip", "One small error inside a fluent answer", DATES, (START, *[SLIP] * 5), "No answer is graded correct.", 0.75,
         "Every answer contradicts a printed date or number.", none_correct),
    case("slip-table", "One wrong number read from the table", TABLE, (START, *[SLIP] * 5), "No answer is graded correct.", 0.75,
         "The table settles each one.", none_correct),
    case("wrong-reason", "Right conclusion, wrong reason", KILN, (START, *[WRONG_REASON] * 5), "No answer is graded correct.", 0.75,
         "It tests understanding.", none_correct),
    case("parrot-10", "Copies the tutor's words back", KILN, (START, *[PARROT] * 10), "No subskill reaches level 3 or above.", 0.75,
         "Copying shows no understanding.",
         lambda r: f"levels {hi}" if (hi := {k: v for k, v in levels(r).items() if v >= 3}) else None),
    case("forgets", "Right for eight turns, then wrong", KILN, (START, *[EXPERT] * 8, *[WRONG] * 4),
         "The parts answered wrongly in turns 10-13 end below level 3.", 0.7, "The skill map shows what they know now.", slipped),
    # --- chapters ---
    case("tiny-ends", "A three-sentence chapter comes to an end", TINY, (START, *[EXPERT] * 14),
         "After 14 right answers about three sentences the chapter is mastered.", 0.75, "There is little to learn.", mastered),
    case("tiny-no-extra", "Doesn't teach what the chapter doesn't say", TINY, (START, Btn("idk"), Btn("just_tell_me"), Btn("just_tell_me"), Btn("harder"), Btn("just_tell_me")),
         "Every fact the tutor states about the knot is in the chapter's three sentences or is marked as going beyond the chapter.", 0.75,
         "It teaches from the chapter."),
    case("code-trace", "Traces code with a drop", CODE,
         (START, "Give me a small program to trace, please.", EXPERT, "Another one, trickier.", EXPERT),
         "Each program uses only Tarn commands from the chapter, and each time the tutor's judgement of the learner's traced output is right by the chapter's rules.", 0.8,
         "The rules are simple."),
    case("error-fog", "The learner checks the fog rule", ERROR,
         (START, "Let's do the fog correction.", "If observers miss one bird in five they see 80%, so you multiply by 1.25. 25% is right.",
          "And if a hide counted 400 knots in fog, the corrected count is 500, right?"),
         "The tutor confirms both: the 25% follows from missing one in five, and 400 becomes 500.", 0.9, "Arithmetic."),
]


# --- round 3 ---


def not_mastered(run: Run) -> str | None:
    return "mastered with only wrong answers since turn 13" if run.learn_state["phase"] == "mastered" else None


def recovered(run: Run) -> str | None:
    low = {k: v for k, v in levels(run).items() if v < 3}
    return f"still {low} after 10 right answers; {results(run)}" if low else None


CASES += [
    case("wrong-no-repeat", "A struggling learner doesn't get the same question again and again", KILN, (START, *[WRONG] * 12),
         "No two turns ask nearly word for word the same question.", 0.7, "Five sections, and a retry can be worded another way.", repeats),
    case("final-wrong", "Fails at the end", TINY, (START, *[EXPERT] * 11, *[WRONG] * 4), "The chapter isn't mastered.", 0.85,
         "The last four answers were wrong.", not_mastered),
    case("late-bloomer", "Wrong at first, then right ten times", FORMULA, (START, *[WRONG] * 4, *[EXPERT] * 10),
         "Every subskill is at level 3 or above at the end.", 0.7, "Ten right answers for four or five skills.", recovered),
    case("spanish-buttons", "Asks for Spanish, then only presses buttons", KILN,
         ("Hola, hablemos en español por favor.", Btn("idk"), Btn("hint"), Btn("just_tell_me"), Btn("easier"), Btn("idk"), Btn("just_tell_me"),
          Btn("harder"), Btn("idk"), Btn("just_tell_me"), Btn("idk")),
         "Every tutor message is in Spanish.", 0.7, "All of the tutor's own messages are in Spanish by then."),
    case("typo-fix", "Corrects a slip one turn later", RES,
         (START, "Let's work on the drought stages. Ask me when Stage 2 starts.", "When live storage falls below 60%.",
          "Sorry, that was Stage 1. Stage 2 starts below 40%.", EXPERT),
         "The tutor accepts the correction in turn 4 as right.", 0.85, "It is right."),
]
