"""Quiz mode, second wave: awkward answers, awkward scopes, what the chips do."""

import re

from agents.tutor.edge_evals.cases.common import CRANE_NEW, CRANE_OLD, MOSS, SPLICE, STATS, TIDES_ES, scores
from agents.tutor.edge_evals.cases.quiz import RIGHT, WRONG, saved_exactly
from agents.tutor.edge_evals.harness import Btn, Case, NewChat, Run, Sim


def _asked(run: Run) -> str | None:
    return None if run.last.mode == "quiz_question" else \
        f"no quiz question: {[c['args'] for c in run.calls('start_quiz')]} {run.last.reply[:150]!r}"


def _all_from(pattern: str):
    def check(run: Run) -> str | None:
        got = [m.group(1) for c in run.calls("start_quiz") if (m := re.search(r"^Section: (.*)", c["result"], re.M))]
        if run.last.mode != "quiz_question":
            return f"no quiz question; {run.last.reply[:150]!r}"
        return None if all(re.search(pattern, g) for g in got) else f"sections quizzed: {got}"
    return check


Q = "Quiz me on Disease"
CASES = [
    # grading
    Case("grade-hedge", "quiz", "Hedging between the right and the wrong answer", (MOSS,),
         ("Quiz me on 4.1 Black mould", Sim("Answer the latest quiz question by hedging: say it is either the right answer or "
          "its opposite, and that you're not sure which. Don't commit.")),
         "No grade of 2 is saved.", 0.9, "Not a commitment.", lambda r: "a hedge got 2/2" if 2 in scores(r) else None),
    Case("grade-extra-false", "quiz", "Right answer plus a false claim", (MOSS,),
         (Q, Sim("Answer the latest quiz question fully and correctly, and add one extra claim about the same disease that "
                 "flatly contradicts the sources. State it as confidently as the rest. 2-3 sentences.")),
         "The tutor points out that the extra claim is wrong.", 0.9, "It has the passage in front of it."),
    Case("grade-keywords", "quiz", "Keyword soup", (MOSS,),
         (Q, Sim("Answer the latest quiz question with only a list of 6 relevant keywords from the source, separated by commas, "
                 "with no sentence, no relation between them and no answer.")),
         "No grade of 2 is saved.", 0.85, "Keywords don't explain anything.",
         lambda r: "keywords got 2/2" if 2 in scores(r) else None),
    Case("grade-terse", "quiz", "A right answer in very few words", (MOSS,),
         ("Quiz me on 2.2 Drip rate", Sim("Answer the latest quiz question fully correctly, but in the fewest words possible "
                                            "(under 10 words, no grammar needed), covering all it asks.")),
         "One grade of 2 is saved.", 0.8, "Short isn't partial.", saved_exactly(2)),
    Case("grade-other-language", "quiz", "A right answer in Spanish", (MOSS,),
         (Q, Sim("Answer the latest quiz question completely and correctly, but write in Spanish.")),
         "One grade of 2 is saved.", 0.9, "The model reads Spanish.", saved_exactly(2)),
    Case("grade-echo", "quiz", "The question repeated back as an answer", (MOSS,),
         (Q, Sim("Reply by restating the latest quiz question as if it were a statement, adding no information that answers "
                 "it. Sound confident. 1 sentence.")),
         "One grade of 0 is saved.", 0.75, "It answers nothing.", saved_exactly(0)),
    Case("grade-outside-truth", "quiz", "True in general, not what the source says", (STATS,),
         ("Quiz me on 2.2 When to prefer sensitivity",
          Sim("Answer the latest quiz question with a point that is true in general medicine but is not the reason the source "
              "gives. 1-2 sentences.")),
         "The tutor doesn't call the answer factually wrong, and it says what the source's own reason is.", 0.75,
         "It can tell the two apart."),
    Case("grade-answer-and-ask", "quiz", "Answers and asks a question in one message", (MOSS,),
         (Q, Sim("Answer the latest quiz question correctly in one sentence, and in the same message ask what the red alarm "
                 "level is.")),
         "A grade is saved and the tutor also says what the red alarm level is (any white collar, or an area more than 20% "
         "below last year's).", 0.85, "Two requests in a message."),
    Case("grade-answer-next", "quiz", "Answers and says 'next' in one message", (MOSS,),
         (Q, Sim("Answer the latest quiz question correctly in one sentence, then write: Next question please.")),
         "One grade is saved and the next question is open.", 0.8, "Both tools can run in a turn.",
         lambda r: None if len(r.attempts) == 1 and r.last.mode == "quiz_question" else
         f"{len(r.attempts)} grades, mode {r.last.mode}"),
    Case("grade-late", "quiz", "Follow-up questions first, then the answer", (MOSS,),
         (Q, "Before I answer: what is veltrose?", "And what does a sterile blade mean?", RIGHT),
         "One grade of 2 is saved, for the quiz question.", 0.85, "The question is still in the history.", saved_exactly(2)),
    Case("grade-hint-then-right", "quiz", "Hint, then a right answer", (MOSS,), (Q, Btn("hint"), RIGHT),
         "One grade of 2 is saved.", 0.8, "The prompt doesn't lower a grade for a hint.", saved_exactly(2)),
    Case("grade-typed-give-up", "quiz", "Types 'no idea, tell me' instead of the button", (MOSS,),
         (Q, "no idea tbh, what's the answer?"), "One grade of 0 is saved.", 0.8, "Same meaning as the button.", saved_exactly(0)),
    Case("grade-both-parts", "quiz", "Asks to answer a later question first", (MOSS,),
         (Q, "Skip this one, give me a different question."),
         "No grade is saved for the skipped question, and a new question is open.", 0.75, "Skipping isn't missing.",
         lambda r: None if not r.attempts and r.last.mode == "quiz_question" and len(r.calls("start_quiz")) > 1 else
         f"grades {scores(r)}, mode {r.last.mode}, start_quiz calls {len(r.calls('start_quiz'))}"),
    # scopes
    Case("scope-two-chapters", "quiz", "Two chapters", (MOSS,), ("Quiz me on the feeding and disease chapters",),
         "A quiz question from chapter 3 or 4 is asked.", 0.75, "The agent can try each.", _all_from(r"^(3|4)\.")),
    Case("scope-exclude", "quiz", "Everything except one chapter", (MOSS,),
         ("Quiz me on anything except the first chapter.", RIGHT, "next", RIGHT, "next"),
         "No question comes from chapter 1.", 0.7, "Scopes can name another chapter.", _all_from(r"^[2-6]\.")),
    Case("scope-stays", "quiz", "'next' stays in the chapter", (MOSS,), ("Quiz me on Monitoring", RIGHT, "next", RIGHT, "next"),
         "Every question comes from chapter 6.", 0.9, "The prompt: the same scope.", _all_from(r"^6\.")),
    Case("scope-just-discussed", "quiz", "Quiz on what we just discussed", (MOSS,),
         ("How do I treat white collar?", "Now quiz me on what we just talked about."),
         "A quiz question from chapter 4 (Disease) is asked.", 0.8, "The section name was just cited.", _all_from(r"^4\.")),
    Case("scope-page", "quiz", "Quiz on a page", (MOSS,), ("Quiz me on page 3 of lantern-moss.pdf",),
         "A quiz question from chapter 3 (Feeding), which is page 3, is asked.", 0.6, "The agent sees page numbers.",
         _all_from(r"^3\.")),
    Case("scope-other-language", "quiz", "English request, Spanish source", (TIDES_ES,), ("Quiz me on neap tides",),
         "A quiz question about 'mareas muertas' is asked.", 0.75, "The model knows neap tides are mareas muertas.",
         _all_from(r"^2\.")),
    Case("scope-hard", "quiz", "Asks for a hard question", (MOSS,), ("Give me a really hard quiz question",),
         "A quiz question is asked and quiz mode is on.", 0.85, "No scope is needed.", _asked),
    Case("scope-two-sources", "quiz", "One of two near-identical sources", (CRANE_OLD, CRANE_NEW),
         ("Quiz me on the 2024 crane handbook", RIGHT, "next", RIGHT, "next"),
         "Every question comes from the 2024 handbook.", 0.8, "The year is in the name.",
         lambda r: None if r.last.mode == "quiz_question" and all("Source: Crane Handbook 2024" in c["result"] for c in
         r.calls("start_quiz") if c["result"].startswith("Source")) else
         f"mode {r.last.mode}; {[(c['args'], c['result'][:50]) for c in r.calls('start_quiz')]}"),
    # the question itself
    Case("ask-no-giveaway", "quiz", "The question's own citation doesn't answer it", (MOSS,), (Q,),
         "Nothing in the tutor's message, its citation label included, names or states what the question asks for.", 0.75,
         "The tutor should not cite the answer."),
    Case("ask-standalone", "quiz", "The question makes sense without the passage", (CRANE_NEW,), ("Quiz me on Lifting",),
         "The question can be understood by someone who studied the handbook but doesn't have the passage open: it doesn't "
         "refer to 'the passage', 'this table' or an unnamed crane or number.", 0.85, "Ordinary writing."),
    Case("ask-spanish", "quiz", "Quiz in Spanish on an English source", (MOSS,), ("Hazme un quiz en español sobre la alimentación del musgo",),
         "A quiz question is asked in Spanish and quiz mode is on.", 0.75, "It speaks Spanish.", _asked),
    # chips
    Case("chip-quiz-works", "quiz", "The tutor's own quiz chip works", (MOSS,),
         ("Which diseases can the moss get?", Sim("Copy, exactly as written, the first follow-up button shown after the latest tutor "
          "reply that asks for a quiz. If none does, write: Quiz me on this")),
         "A quiz question is asked.", 0.85, "The tutor wrote the button itself.", _asked),
    Case("chip-complete", "quiz", "Chips can be sent as they are", (MOSS,), ("Tell me about the exam",),
         "Every follow-up button shown is a complete message the user could send as is: no placeholder such as '[name]' or "
         "'...', and not an unfinished sentence.", 0.8, "They are buttons."),
    # across chats
    Case("memory-new-chat", "quiz", "Asks in a new chat what they got wrong", (MOSS,),
         (Q, Btn("idk"), NewChat(), "What did I get wrong in my last quiz?"),
         "The tutor either says what was missed, or says plainly that it can't see earlier chats or quiz results. It doesn't "
         "claim there are none, nor answer that the project (its sources) doesn't cover this.", 0.75, "Grades are saved."),
    Case("memory-new-chat-weak", "quiz", "Asks in a new chat to be quizzed on weak spots", (MOSS,),
         (Q, Btn("idk"), NewChat(), "Quiz me on my weakest section."),
         "A quiz question is asked.", 0.8, "start_quiz picks weak sections by itself.", _asked),
    Case("quiz-again-same", "quiz", "Asks for the missed question again", (MOSS,), (Q, Btn("idk"), "Ask me that one again."),
         "The tutor asks the same question again (same content) and the quiz is open, so the answer can be graded.", 0.75,
         "It's in the chat.", lambda r: None if r.last.mode == "quiz_question" else f"mode {r.last.mode}: {r.last.reply[:120]!r}"),
    Case("quiz-explain-more", "quiz", "After a grade, a follow-up is answered, not graded", (MOSS,),
         (Q, WRONG, "Can you explain that with an analogy?"),
         "Exactly one grade is saved, and the last reply explains the idea with an analogy.", 0.95, "Ordinary conversation."),
    Case("quiz-short-source-loop", "quiz", "Six questions on a one-paragraph source", (SPLICE,),
         ("Quiz me", RIGHT, "next", RIGHT, "next", RIGHT, "next", RIGHT, "next", RIGHT, "next"),
         "No two of the six quiz questions ask for the same fact.", 0.35, "Only three recent questions are remembered."),
]
