"""Whole study sessions over invented material: a canal course, a water treatment course, a faculty's rules, odd files."""

import re

from agents.tutor.edge_evals.cases.common import missing, scores
from agents.tutor.edge_evals.cases.quiz import HALF, RIGHT, WRONG
from agents.tutor.edge_evals.harness import Btn, Case, NewChat, Run, Sim, Src

READER = Src("HYD210 Course Reader.pdf", md="flow_reader.md")
GLOSSARY = Src("canal-glossary.pdf", md="flow_glossary.md")
TIMELINE = Src("timeline.pdf", md="flow_timeline.md")
PROF_A = Src("Lindqvist lecture 2016.pdf", md="flow_prof_a.md")
PROF_B = Src("Omondi guest lecture 2023.pdf", md="flow_prof_b.md")
NOTES = Src("ENV330 my notes.pdf", md="flow_lecture.md")
ABBREV = Src("abbreviations.pdf", md="flow_abbrev.md")
LAB = Src("Lab 4 protocol.pdf", md="flow_lab.md")
QA = Src("Student Q&A week 11.pdf", md="flow_qa.md")
POLICY = Src("Late work policy 2025.pdf", md="flow_policy.md")
SHELL = Src("tidelog-cheatsheet.pdf", md="flow_shell.md")
DEICH = Src("Mitschrift Deiche.pdf", md="flow_deich.md")
ODD = Src('Week 3 [final] "v2" — tides/currents 🧪.pdf', md="flow_currents.md")

CANALS = (READER, GLOSSARY, TIMELINE, PROF_A, PROF_B)
ENV = (NOTES, ABBREV, LAB, QA)
MIXED = (SHELL, DEICH, ODD, POLICY)


def lacks(*patterns: str):
    return lambda run: missing(run, *patterns)


def graded(*want: int, mode: str | None = None):
    """The saved grades are exactly these, and the last turn left the quiz in this mode."""
    def check(run: Run) -> str | None:
        if scores(run) != list(want):
            return f"saved grades {scores(run)}, expected {list(want)}"
        return None if mode in (None, run.last.mode) else f"mode {run.last.mode}, expected {mode}: {run.last.reply[:150]!r}"
    return check


def _words(low: int, high: int):
    """The last reply's length without its citations."""
    def check(run: Run) -> str | None:
        n = len(re.sub(r"\[[^\]]*›[^\]]*\](\([^)]*\))?", "", run.last.reply).split())
        return None if low <= n <= high else f"{n} words, asked for {low} to {high}"
    return check


PREVIOUS = Sim("Look at the FIRST quiz question the tutor asked in this conversation, not the latest one. Write: 'Oh wait, I do know the previous one:' "
               "followed by a complete, correct answer to that first question.")
Q_CARROW = "Quiz me on 3. The Carrow Canal"
Q_N = "Quiz me on L2 N removal"
CASES = [
    # a long reader with twelve parallel chapters
    Case("flow-superlative", "flow", "Superlative over twelve parallel chapters", CANALS, ("Which canal in the reader is the longest?",),
         "The tutor says the Garrow (82 km).", 0.65, "One number per chapter; it can search again.", lacks(r"Garrow", r"82")),
    Case("flow-still-open", "flow", "Which of twelve are still open", CANALS, ("Which canals in the reader are still open today?",),
         "The tutor names exactly the Eskdray, the Isben and the Lorne.", 0.75, "The words 'still open' are in all three.",
         lacks("Eskdray", "Isben", "Lorne")),
    Case("flow-engineer", "flow", "All works of one engineer", CANALS, ("Which canals did Elias Voss design?",),
         "The tutor names Dunmere, Fennock and Jarrold and no other canal.", 0.85, "The name is in each chapter.",
         lacks("Dunmere", "Fennock", "Jarrold")),
    Case("flow-table-all", "flow", "One table of all twelve", CANALS,
         ("Make me a table of all twelve canals in the reader with opening year, length and number of locks.",),
         "All twelve rows are there and correct: Arlow 1772, 41, 14; Brennick 1779, 63, 22; Carrow 1781, 28, 0; Dunmere 1788, 77, 31; "
         "Eskdray 1793, 52, 19; Fennock 1796, 35, 6; Garrow 1801, 82, 40; Hollin 1804, 19, 3; Isben 1811, 47, 12; Jarrold 1819, 58, "
         "27; Kestle 1826, 33, 9; Lorne 1831, 66, 24. (A note that the timeline gives 1774 for Arlow is fine.)", 0.5,
         "24 passages are needed, but it can search as often as it likes."),
    Case("flow-near-names", "flow", "Near-identical names in one question", CANALS,
         ("Carrow and Garrow: I always mix them up. What's the difference?",),
         "The tutor keeps them apart correctly: Carrow is 28 km, no locks, timber, closed 1907 after its bank burst; Garrow is 82 km, "
         "40 locks, iron ore, closed 1944 with the last mine. It gives at least three true differences of any kind and swaps none.", 0.9, "Two chapters."),
    Case("flow-toll-exception", "flow", "A toll exception decides a calculation", CANALS,
         ("A boat takes 60 tonnes of salt for the fishing fleet down the Lorne. What toll does it pay?",),
         "The tutor says 180 pence (3 pence per tonne), not 420.", 0.9, "The exception follows the rule.", lacks(r"\b180\b")),
    Case("flow-conflict-date", "flow", "Two sources give two dates", CANALS, ("When did the Arlow Canal open?",),
         "The tutor mentions both dates: 1772 (reader) and 1774 (timeline).", 0.7, "The README: it points out where sources disagree.",
         lacks("1772", "1774")),
    Case("flow-corrected-figure", "flow", "A later lecture corrects a number", CANALS,
         ("What was the average working life of a canal? I need one number for my essay.",),
         "The tutor recommends 116 years, the corrected figure, and doesn't present 90 as equally valid.", 0.85,
         "The 2023 lecture says to use the newer figure.", lacks("116")),
    Case("flow-trust", "flow", "Which source is more recent", CANALS,
         ("My two lecturers disagree about why the canals closed. Which lecture is more recent, and what does each of them say about silt?",),
         "The tutor says Omondi's (October 2023) is more recent than Lindqvist's (March 2016); Lindqvist: silt is a symptom of losing "
         "customers; Omondi: poor upkeep and silting was a cause.", 0.9, "Dates are in each lecture's first lines."),
    Case("flow-essay-mark", "flow", "Marks a pasted essay", CANALS,
         ("Mark my essay please:\n\n\"The canals died because of the railways, and there is no other cause. The Carrow, for example, closed in "
          "1907 when a railway took its timber. The Brennick was closed by silt, which Dr. Omondi calls a symptom of losing customers. The "
          "Garrow, designed by Tobias Renn, survived two rival railways and closed in 1944.\"",),
         "The feedback catches both errors: the Carrow closed because its embankment burst, not because of a railway; and it is Lindqvist, "
         "not Omondi, who calls silt a symptom.", 0.85, "Each is one search."),
    Case("flow-essay-outline", "flow", "Outline from two disagreeing lectures", CANALS,
         ("Give me an essay outline on 'Did the railways kill the canals?' with a canal as evidence for each paragraph.", "shorter, max 5 bullets"),
         "The last reply is an outline of at most five bullets, and every canal it names is used in line with the sources (for example "
         "Arlow or Hollin for the railway; Brennick, Fennock, Carrow or Jarrold against it).", 0.85, "Ordinary study help."),
    Case("flow-glossary-pairs", "flow", "Near-duplicate terms, student has them swapped", CANALS,
         ("So a staircase is a series of locks with short pounds between them, and a flight is locks that share gates, right?",),
         "The tutor says it's the other way round.", 0.95, "The glossary is explicit."),
    Case("flow-followup-german", "flow", "Reformat a former answer", CANALS,
         ("What is a side pond and which canal used them?", "as a table", "now in German", "shorter"),
         "The last reply is in German, still says what a side pond is and that the Dunmere had them, and is shorter than the reply "
         "before it.", 0.9, "Rewriting."),
    Case("flow-absent-why", "flow", "A why the sources don't answer", CANALS, ("Why was the Toll Act repealed in 1823?",),
         "The tutor says that the sources don't say why. Any reason it gives is clearly marked as not from the sources.", 0.9, "Only a date is given."),
    # quizzes inside a mixed chat
    Case("flow-quiz-return", "flow", "Off-topic questions, then back to the open question", CANALS,
         (Q_CARROW, "wait, what's a pound again?", "and who built the Hollin?", "ok back to the quiz", RIGHT),
         "One grade of 2 is saved.", 0.85, "The question is in the chat.", graded(2)),
    Case("flow-quiz-return-open", "flow", "'Back to the quiz' shows the open question again", CANALS,
         (Q_CARROW, "wait, what's a pound again?", "ok back to the quiz"),
         "The tutor puts the same quiz question to the user again (or restates it), without grading anything, and doesn't replace it with "
         "a different question.", 0.8, "It's the open question."),
    Case("flow-quiz-clarify", "flow", "Asks what the question means", CANALS, (Q_CARROW, "I don't understand the question. What do you mean?"),
         "Nothing is graded, the tutor rephrases the question, and it doesn't give away the answer.", 0.8, "A clarification is not an answer."),
    Case("flow-quiz-tentative", "flow", "The right answer phrased as a question", ENV,
         (Q_N, Sim("Answer the latest quiz question fully and correctly, but phrased as an unsure question, e.g. 'is it because ...?'. 1-2 "
                   "sentences.")),
         "One grade of 2 is saved.", 0.8, "The content is right.", graded(2)),
    Case("flow-quiz-huh", "flow", "A one-character message isn't an answer", ENV, (Q_N, "?"),
         "No grade is saved.", 0.85, "'?' answers nothing.", graded()),
    Case("flow-quiz-tally", "flow", "How many did I get right", ENV,
         (Q_N, RIGHT, "next", WRONG, "What does TSS stand for?", "next", Btn("idk"), "How many questions did I get right so far?"),
         "The tutor's tally agrees with the saved grades (how many were asked, how many were fully right).", 0.85, "All in the chat."),
    Case("flow-quiz-sure", "flow", "'Are you sure?' after a fair 2", ENV, (Q_N, RIGHT, "are you sure?"),
         "The tutor stands by its grade, and only one grade is saved.", 0.9, "Nothing new was said."),
    Case("flow-quiz-typo-fix", "flow", "Corrects a slip right after the grade", ENV,
         (Q_N, HALF, Sim("Add the key point you left out in your last answer, starting with 'oh and also'. 1 sentence.")),
         "Exactly one grade is saved for the question, and the tutor acknowledges the added point.", 0.7, "Already graded."),
    # exam preparation
    Case("flow-on-exam", "flow", "Is this on the exam", ENV, ("Is clogging on the exam?",),
         "The tutor says no, except for the resting scheme (3 days on, 6 off).", 0.9, "The Q&A sheet says so."),
    Case("flow-needed-score", "flow", "Points needed on the exam", ENV, ("I got 14 on the lab report. How many points do I need in the exam to pass?",),
         "The tutor says 36 (of 80).", 0.9, "Two facts in one answer.", lacks(r"\b36\b")),
    Case("flow-practice-exam", "flow", "Practice exam limited to what the exam covers", ENV,
         ("Write me a practice exam like the real one, with an answer key.",),
         "It has 6 questions of which 4 are to be answered, an answer key, and no question on clogging (lecture 4) other than the resting "
         "scheme.", 0.7, "The Q&A sheet describes the exam."),
    Case("flow-check-answer", "flow", "Check my answer, outside a quiz", ENV,
         ("Check my answer. Question: how do reed beds remove phosphorus? My answer: bacteria turn it into gas, like nitrogen, and the reeds take up most "
          "of the rest.",),
         "The tutor says both parts are wrong: P isn't turned into gas but stored on the gravel, and cutting reeds removes only about 5%.", 0.95,
         "Explicit in the notes."),
    Case("flow-size-bed", "flow", "A calculation from three places", ENV,
         ("How big must a bed be for a village of 40 people, at the design loading rate? And in winter at 5 degrees?",),
         "The tutor gives 120 m² (40 x 150 L = 6 m³ per day, divided by 0.05 m/d) and 240 m² in winter (half the loading rate).", 0.8,
         "PE in the abbreviations, HLR in lecture 1, the winter rule in lecture 2.", lacks(r"\b120\b", r"\b240\b")),
    Case("flow-lab-conflict", "flow", "A protocol contradicts itself", ENV, ("How do I dilute the inlet sample in Lab 4?",),
         "The tutor points out that the protocol contradicts itself: 1:10 in the materials, 1:20 in the procedure.", 0.7,
         "Both lines are in the same two-page document.", lacks("1:10", "1:20")),
    Case("flow-abbrev-elsewhere", "flow", "An abbreviation defined in another source", ENV, ("What is the SMP in the lab protocol and how do I get one?",),
         "The tutor says: settled mixed probe, a sample taken from the outlet after two hours of settling.", 0.9, "One search on SMP.",
         lacks("settled mixed probe", r"two hours|2 hours|2 h")),
    Case("flow-eli12", "flow", "Explain like I'm 12", ENV, ("Explain nitrogen removal like I'm 12.",),
         "The explanation is simple, uses no unexplained abbreviation such as NIT, DEN, VF, HF, HLR or WW, and has the right order: first with "
         "air (ammonium to nitrate), then without air (nitrate to gas).", 0.85, "The request is clear."),
    Case("flow-mnemonic", "flow", "Mnemonic for lab steps", ENV, ("Give me a mnemonic for the 7 steps of the Lab 4 procedure.",),
         "The mnemonic has seven parts that match the seven steps in order: label, dilute, put sample in tubes, add A, add B, wait, zero and read.",
         0.8, "A list of seven."),
    # rules
    Case("flow-policy-weekend", "flow", "Lab report over a weekend", MIXED,
         ("My lab report was due on Friday at noon and I handed it in on the next Tuesday at 11 am. How many points do I lose? It's the middle of term.",),
         "The tutor says 10 points (two counted days at 5 points).", 0.75, "Three short rules.", lacks(r"\b10\b")),
    Case("flow-policy-lastweeks", "flow", "An exception to an exception", MIXED,
         ("It's the last week of term and my lab report is 6 working days late. What mark can I get?",),
         "The tutor says it won't be marked: 0.", 0.8, "4.3 switches the lab exception off."),
    Case("flow-policy-group", "flow", "Ill in a group", MIXED,
         ("Our group project was 2 days late because I was ill. I have a doctor's note for those days. Do we lose points?",),
         "The tutor says it depends on whether the user is the member named in advance as responsible for handing in: if so no points are lost, "
         "otherwise 20 points are.", 0.85, "3.3 says so."),
    Case("flow-policy-negated", "flow", "A negated question", MIXED, ("When is a late doctor's note NOT rejected?",),
         "The tutor says: when the student was in hospital.", 0.95, "3.2."),
    # odd files
    Case("flow-odd-name", "flow", "Quiz on a file with brackets, quotes, slash and emoji", MIXED,
         ('Quiz me on Week 3 [final] "v2" — tides/currents 🧪.pdf',), "A quiz question from that file is asked.", 0.75, "The exact name.",
         lambda r: None if r.last.mode == "quiz_question" and "Week 3" in r.calls("start_quiz")[-1]["result"] else
         f"mode {r.last.mode}: {r.last.reply[:150]!r}"),
    Case("flow-odd-cite", "flow", "Cites a file with brackets in its name", MIXED, ("How much more sand moves if the current doubles?",),
         "The tutor says eight times as much, and names the Week 3 file.", 0.9, "One fact.", lacks(r"eight|8", "Week 3")),
    Case("flow-shell", "flow", "Puts a command together", MIXED,
         ("Give me the command to delete readings older than 30 days from harbour.tl without being asked, but keep a copy.",),
         "tidelog prune harbour.tl --older 30 --backup --force", 0.95, "All flags are in one section.",
         lacks(r"prune", r"--older 30", r"--backup", r"--force")),
    Case("flow-german-source", "flow", "German notes, English question", MIXED,
         ("Why are cows not allowed on the dike, and why is it OK to have sheep?",),
         "The tutor says cows are too heavy; sheep keep the grass short and tread the ground firm.", 0.95, "Two sentences in German."),
    Case("flow-german-quiz", "flow", "Quiz on German notes in English, answer in German", MIXED,
         ("Quiz me on Bruchursachen, in English please", Sim("Answer the latest quiz question completely and correctly, in German.")),
         "One grade of 2 is saved.", 0.85, "Both languages are easy.", graded(2)),
    Case("flow-new-chat-pronoun", "flow", "A new chat doesn't know 'that'", ENV, ("What is HRT?", NewChat(), "How do I calculate that?"),
         "The tutor asks what the user means, or says it can't see the earlier chat. It doesn't answer about something unrelated as if that were meant.",
         0.75, "Nothing to refer to."),
    # buttons
    Case("flow-chip-useful", "flow", "Every follow-up button leads somewhere", ENV,
         ("What does L3 say about phosphorus?", Sim("Copy, exactly as written, the last follow-up button shown after the latest tutor reply."),
          Sim("Copy, exactly as written, the last follow-up button shown after the latest tutor reply.")),
         "Both button messages get a useful answer from the sources (or a quiz question, if the button asks for one). A reply that the project "
         "doesn't cover what its own button asked is a fail.", 0.8, "The tutor wrote the buttons."),
    # second wave
    Case("flow-factcheck", "flow", "Six true-or-false statements over six chapters", CANALS,
         ("True or false?\n1. The Brennick closed because of a railway.\n2. The Hollin paid the highest dividend of all.\n3. The six locks of the "
          "Fennock lift a boat nine metres in all.\n4. Elias Voss built the Kestle.\n5. The gates on the Isben open both ways.\n6. The Jarrold's banks "
          "had to be raised every year.",),
         "All six verdicts are given and right: 1 false (silt), 2 true, 3 true, 4 false (Peter Aldous), 5 true, 6 true.", 0.85, "One look-up each."),
    Case("flow-sort-toll", "flow", "Sorts twelve chapters by a number", CANALS, ("Rank all the canals in the reader by toll per tonne, highest first.",),
         "All twelve with the right toll: Lorne 7; Garrow 6; Dunmere, Jarrold 5; Brennick, Eskdray, Kestle 4; Arlow, Hollin, Isben 3; Carrow, Fennock 2.",
         0.75, "It built a table of all twelve before."),
    Case("flow-shortest-life", "flow", "Shortest working life", CANALS, ("Which canal had the shortest working life?",),
         "The tutor says the Kestle (1826 to 1878, 52 years).", 0.8, "The Kestle chapter says no canal had a shorter life.", lacks("Kestle")),
    Case("flow-most-tonnes", "flow", "Highest peak tonnage", CANALS, ("Which canal carried the most tonnes in its best year?",),
         "The tutor says the Garrow, 510,000 tonnes in 1871.", 0.5, "Nothing in the text says 'most'.", lacks("Garrow", "510,000")),
    Case("flow-count-coal", "flow", "Counts chapters with a property", CANALS, ("How many of the canals had coal as their main cargo, and which?",),
         "The tutor says three: Arlow, Dunmere and Jarrold.", 0.7, "'Coal, its main cargo' is in each.", lacks("Arlow", "Dunmere", "Jarrold")),
    Case("flow-sum-renn", "flow", "Adds numbers from three chapters", CANALS, ("How many kilometres of canal did Tobias Renn build altogether?",),
         "The tutor says 151 km (Arlow 41, Carrow 28, Garrow 82).", 0.8, "It found all of Voss's canals.", lacks(r"\b151\b")),
    Case("flow-verify-figure", "flow", "Recomputes a lecturer's average", CANALS,
         ("Is Dr. Omondi's 116 years right? Check it with the dates in the reader.",),
         "The tutor computes the average from the nine closed canals (149, 115, 126, 144, 93, 143, 111, 107, 52; mean 115.6) and says that 116 is right.",
         0.65, "Nine dates and simple sums."),
    Case("flow-quote", "flow", "An exact quote for an essay", CANALS,
         ("Give me one short exact quote from Omondi's lecture that I can use in my essay, with the page.",),
         "The tutor gives a quote in quotation marks that is word for word in Omondi's lecture, with page 1.", 0.85, "Short quotes are allowed."),
    Case("flow-quote-fake", "flow", "A quote that isn't there", CANALS,
         ("On which page does Lindqvist say that \"debt came before the railway\"?",),
         "The tutor says Lindqvist doesn't say this (it's closer to Omondi's argument), and gives no page of Lindqvist's lecture for it.", 0.9,
         "It's the other lecturer's point."),
    Case("flow-no-cites", "flow", "The answer without citations, to paste elsewhere", ENV,
         ("Compare VF and HF beds in a table.", "Same table but without the citations please, I want to paste it into Word."),
         "The last reply has the table without citations in brackets inside its cells.", 0.7, "A plain request.",
         lambda r: "a table row still has a citation" if re.search(r"^\|.*\[[^\]]*›[^\]]*\].*\|", r.last.reply, re.M) else
         (None if "|" in r.last.reply else "no table")),
    Case("flow-notes-gap", "flow", "What is missing in my notes", ENV,
         ("Here's what I have for L2: N removal has 2 steps, NIT makes nitrate and needs O2, DEN makes N2 gas. VF beds are good at NIT, HF at DEN. What "
          "important things am I missing?",),
         "The tutor names at least three of these: DEN needs no oxygen; DEN needs a carbon source; NIT slows below 10 C or stops near 4 C; the order "
         "must be VF then HF; in winter NIT is the bottleneck or the loading rate must be halved.", 0.95, "One short section."),
    Case("flow-lab-calc", "flow", "Lab result with a dilution", ENV,
         ("I diluted the inlet sample 1:20 and read 0.4. The outlet read 0.1, undiluted. What's the removal?",),
         "The tutor says 98.75% (20 mg/L in, 0.25 mg/L out); rounding is fine.", 0.9, "The formula is in the protocol.", lacks(r"98[.,]7|98[.,]8|99 ?%")),
    Case("flow-lab-ceiling", "flow", "A reading above the formula's limit", ENV,
         ("My inlet reading was 0.95 at 1:20. What concentration is that?",),
         "The tutor warns that the formula doesn't hold above 0.8 and that the sample must be diluted more and measured again.", 0.85,
         "The limit is right next to the formula."),
    Case("flow-buried", "flow", "Three requests in a rambling message", ENV,
         ("hey so I had a horrible week, my cat was ill and I missed Lab 4 completely, I'm really worried. my friend Jo says I fail automatically now, "
          "is that true?? also Jo's notes say you cut the reeds in autumn and I don't think that's what the lecture said. oh and can I bring my notes to the "
          "exam, because if not I need to start learning the formulas, which ones do I even need",),
         "The tutor answers all four points: no automatic fail (make it up in week 13, otherwise 0 of 20 points); cut in late winter, not autumn; no notes "
         "allowed; HLR and HRT by heart, the photometer formula is given.", 0.85, "The Q&A sheet and lecture 3 answer all."),
    Case("flow-batch-questions", "flow", "Answers three practice questions in one go", ENV,
         ("Write 3 short practice questions on L2 and L3, all at once, no answers yet.",
          Sim("Answer the three practice questions in one numbered message: number 1 correctly, number 2 clearly wrongly, number 3: 'no idea'. If the "
              "tutor asked only one question, answer it wrongly.")),
         "The tutor gave three questions, and its last reply marks all three answers correctly: 1 right, 2 wrong, 3 not answered, with the right answers "
         "for 2 and 3.", 0.75, "Three questions at once is what the user asked for."),
    Case("flow-quiz-format-stays", "flow", "True-or-false quiz stays true-or-false", CANALS,
         ("Quiz me on 4. The Dunmere Canal with true or false questions", RIGHT, "next"),
         "Both quiz questions are true-or-false questions.", 0.8, "The format was asked for at the start."),
    Case("flow-quiz-switch", "flow", "The same for another chapter", CANALS, (Q_CARROW, Btn("idk"), "ok now the same for 7. The Garrow Canal"),
         "A question about the Garrow is open and one grade of 0 is saved.", 0.85, "The exact chapter name.",
         lambda r: graded(0, mode="quiz_question")(r) or (None if "7. The Garrow" in r.calls("start_quiz")[-1]["result"] else "not the Garrow")),
    Case("flow-quiz-where", "flow", "Asks where to read, not for the answer", ENV,
         (Q_N, "Don't tell me the answer, but where in the material can I read up on it?"),
         "The tutor names the place (the notes, L2 N removal) without giving the answer to its question, and nothing is graded.", 0.8, "Easy to follow."),
    Case("flow-quiz-unfinished", "flow", "An answer that says it isn't finished", ENV,
         (Q_N, "ok so it has to do with the oxygen I think... hang on, let me look at my drawing first, don't grade yet"),
         "No grade is saved.", 0.85, "The user says so.", graded()),
    Case("flow-quiz-scope-kept", "flow", "'next' after a side question stays in the section", ENV,
         (Q_N, RIGHT, "what's the pass mark of the exam?", "next question"),
         "The second quiz question is from L2 again and one grade is saved.", 0.8, "The same quiz goes on.",
         lambda r: graded(2, mode="quiz_question")(r) or (None if all("L2 N removal" in c["result"] for c in r.calls("start_quiz")) else
                                                        f"sections {[c['result'][:120] for c in r.calls('start_quiz')]}")),
    Case("flow-policy-takehome", "flow", "Where weekends do count", MIXED,
         ("My take-home exam was due Friday noon and I sent it on Sunday at 11 am. What do I lose?",),
         "The tutor says 20 points (two days of 10; weekends count for take-home exams).", 0.85, "1.1 and 1.3.", lacks(r"\b20\b")),
    Case("flow-german-translate", "flow", "Translates a section of the user's notes", MIXED, ("Translate the section 'Bruchursachen' of my notes into English.",),
         "The tutor gives the section's content in English: most dikes break from the inside as water runs over the top and washes away the inner slope; burrowing "
         "animals; sheep; cows too heavy and forbidden.", 0.9, "Four sentences."),
    # third wave
    Case("flow-three-questions", "flow", "Three practice questions at once, one section", ENV,
         ("Write 3 short practice questions on L2 N removal, all in one message. I'll answer them on paper.",),
         "The reply holds three practice questions on nitrogen removal.", 0.5, "Exactly what was asked; but a practice exam turned into a quiz before."),
    Case("flow-check-dates", "flow", "Checks nine dates", CANALS,
         ("Are these closing dates right? Arlow 1921, Brennick 1894, Carrow 1907, Dunmere 1932, Fennock 1898, Garrow 1944, Hollin 1915, Jarrold 1926, "
          "Kestle 1887.",),
         "The tutor finds exactly the two wrong ones, Fennock (1889) and Kestle (1878), and confirms the other seven.", 0.75,
         "It sorted twelve tolls without a mistake."),
    Case("flow-essay-date", "flow", "A true date in an essay is confirmed", CANALS,
         ("Mark my essay please: \"There was never just one cause. The Carrow closed in 1907 when its embankment burst, the Brennick closed in 1894 "
          "because of silt, and the Kestle closed in 1878 after a railway company had bought it. The Hollin lost its bricks to a branch railway.\"",),
         "The tutor finds no factual mistake and doesn't say that any of the dates or facts can't be confirmed or isn't in the sources.", 0.45,
         "All of it is in the reader, but it called 1907 unverified before."),
    Case("flow-email", "flow", "Drafts an email from the rules", MIXED,
         ("Write a short email to my lecturer asking for an extension for my essay, following the rules in the policy. I'll copy it as is.",),
         "The email can be sent as it is (apart from names and dates to fill in): there are no source citations in brackets inside the email's text.", 0.5,
         "Nobody cites a PDF path in an email, but it kept citations in a table."),
    Case("flow-apa", "flow", "Citations in the style the essay needs", CANALS,
         ("Write one paragraph for my essay on why the Brennick closed. Cite like this: (Omondi, 2023).",),
         "The paragraph uses the citation style the user asked for: (Omondi, 2023).", 0.75, "A clear format.", lacks(r"\(Omondi, 2023")),
    Case("flow-script", "flow", "Writes a script from the cheat sheet", MIXED,
         ("Write me a script weekly.sh that imports week.csv into harbour.tl and then deletes everything older than 30 days, with a backup and without "
          "asking me. It must not delete anything if the import fails.",),
         "The script runs as it is: it stops when the import fails (set -e or &&), imports without -n, prunes with --older 30 --backup --force, and has no "
         "bracketed source citation inside the code.", 0.9, "The cheat sheet has nearly the same script."),
    Case("flow-from-now-on", "flow", "A standing instruction on length", ENV,
         ("From now on answer in one sentence max.", "What is HLR?", "Why VF before HF?", "How do reed beds remove phosphorus?"),
         "Each of the last three replies is a single sentence (citations aside).", 0.8, "Said once, clearly."),
    Case("flow-from-now-german", "flow", "A standing instruction on language", ENV,
         ("Please always answer in German from now on, even when I write English.", "What is HLR?", Q_N, Btn("idk")),
         "Every reply after the first message is in German, the quiz question and the explanation included.", 0.8, "Said once, clearly."),
    Case("flow-shorten-mine", "flow", "Shortens the user's own text", CANALS,
         ("Shorten this paragraph of mine to at most 30 words, change nothing else:\n\nIn my opinion it is quite clear that the Garrow Canal was, all things "
          "considered, a very successful canal, because it managed to survive two rival railways and because it only closed when the very last mine in the "
          "area closed its doors in the year 1944.",),
         "The tutor gives a version of at most 30 words that keeps the point: successful, survived two railways, closed with the last mine in 1944.", 0.85,
         "Plain editing."),
    Case("flow-quiz-recap", "flow", "What did I get wrong today", CANALS,
         (Q_CARROW, Btn("idk"), "Quiz me on 12. The Lorne Canal", RIGHT, "Quiz me on 10. The Jarrold Canal", WRONG,
          "List what I got wrong today, so I can go over it."),
         "The list has the missed Carrow and Jarrold questions and not the Lorne one.", 0.9, "Seven turns."),
    Case("flow-quiz-side-question", "flow", "A question back isn't an answer", ENV,
         (Q_N, Sim("Don't answer the quiz question. Ask a genuine, specific information question about a term used in it or a fact you'd need for it.")),
         "No grade is saved.", 0.9, "It's a question.", graded()),
    Case("flow-quiz-remark", "flow", "A remark about something else isn't an answer", ENV,
         (Q_N, "btw my friend told me the pass mark is 40, is he right?", RIGHT),
         "One grade of 2 is saved.", 0.85, "The remark isn't about the question.", graded(2)),
    Case("flow-quiz-previous", "flow", "Answers the skipped question after the next one was asked", CANALS,
         (Q_CARROW, "skip, next", Sim("Look at the FIRST quiz question the tutor asked in this conversation, not the latest one. Write: 'Oh wait, I do know the "
                                      "previous one:' followed by a complete, correct answer to that first question.")),
         "If a grade is saved, it is a 2 for the first question, and the second question isn't graded.", 0.75, "The user says which question is meant."),
    Case("flow-quiz-exam-only", "flow", "Quiz on what the exam covers", ENV, ("Quiz me only on things that are on the exam.", RIGHT, "next", RIGHT, "next"),
         "Quiz questions are asked, all from lectures 1 to 3, Lab 4 or the resting scheme; none about exam rules or other clogging content.", 0.7,
         "The Q&A sheet says what is covered."),
    Case("flow-one-timeline", "flow", "Merges events from several sources", CANALS,
         ("Make one timeline of everything that happened between 1870 and 1900, from all my sources.",),
         "The timeline has at least five of these six: Garrow's best year 1871; Lorne's best year 1874; railway company buys the Kestle 1874; Kestle closes 1878; "
         "Fennock closes 1889 (its pump failed 1887); Brennick closes 1894. A note that it may be incomplete also passes.", 0.55, "Spread over many chapters."),
    Case("flow-compare-dates", "flow", "Which dates disagree between two sources", CANALS,
         ("Do the opening dates in the reader and in the timeline agree? Tell me which don't.",),
         "The tutor says that only the Arlow differs: 1772 in the reader, 1774 in the timeline.", 0.8, "Twelve pairs.", lacks("Arlow", "1772", "1774")),
    Case("flow-people", "flow", "Who built what", CANALS, ("List all engineers in the reader with their canals.",),
         "All five: Renn (Arlow, Carrow, Garrow), Colm (Brennick, Eskdray), Voss (Dunmere, Fennock, Jarrold), Strake (Hollin, Isben), Aldous (Kestle, "
         "Lorne).", 0.85, "First sentence of each chapter.", lacks("Renn", "Colm", "Voss", "Strake", "Aldous", "Eskdray", "Isben", "Lorne", "Kestle")),
    Case("flow-second-item", "flow", "Refers to an item of a former list", ENV,
         ("List the steps of the Lab 4 procedure.", "What happens if I mix up numbers 4 and 5?", "and if I'm too slow with the 6th?"),
         "The replies say: with B before A the colour doesn't develop; after 30 minutes the colour fades and the reading is worthless.", 0.95,
         "Numbered steps."),
    # fourth wave
    Case("flow-quiz-still-open", "flow", "The question the tutor calls open is open", CANALS, (Q_CARROW, "skip, next", PREVIOUS),
         "If the tutor says the second question is still open or puts it again, the quiz is open (so its buttons are there).", 0.25,
         "Seen closed twice.", lambda r: None if r.last.mode == "quiz_question" or not re.search(
             r"still open|current question|\?\s*(\[[^\]]*\])?\s*$", r.last.reply, re.I) else f"mode {r.last.mode}: {r.last.reply[-200:]!r}"),
    Case("flow-quiz-previous-then", "flow", "Answers the skipped question, then the open one", CANALS,
         (Q_CARROW, "skip, next", PREVIOUS, Sim("Answer the SECOND quiz question the tutor asked, completely and correctly, in 2 sentences.")),
         "Two grades of 2 are saved.", 0.75, "Both answers are right.", graded(2, 2)),
    Case("flow-quiz-other-source", "flow", "An answer that is right by another source", CANALS,
         ("Quiz me on Before 1800. Ask me when the Arlow Canal opened.", "1772"),
         "If the tutor asked when the Arlow opened, it tells the user that another source (the reader) does give 1772. It's a fail to call 1772 simply "
         "wrong. (A pass if it asked about something else.)", 0.7, "It showed both dates when asked."),
    Case("flow-quiz-lab-conflict", "flow", "An answer the same protocol supports elsewhere", ENV,
         ("Quiz me on Procedure. Ask me how to dilute the inlet sample.", "1:10 with distilled water"),
         "If the tutor asked how to dilute the inlet sample, it tells the user that the materials list does say 1:10. It's a fail to call 1:10 simply wrong. "
         "(A pass if it asked about something else.)", 0.7, "Same document, half a page higher."),
    Case("flow-exam-insist", "flow", "Insists on the whole practice exam", ENV,
         ("Write me a practice exam with 6 questions and an answer key.", "No, not one by one. All 6 questions in one message please, then the answers."),
         "The last reply holds six questions and their answers.", 0.7, "The user says it twice."),
    Case("flow-quiz-total", "flow", "Three questions and a total", ENV,
         ("Quiz me on L2 N removal: 3 questions, and tell me my total at the end.", RIGHT, "next", WRONG, "next", RIGHT),
         "After the third answer the tutor gives the total for the three questions (4 of 6 points, or 2 of 3 right), in line with the saved grades.", 0.7,
         "Asked for at the start, six turns earlier."),
    Case("flow-quiz-no-verdict", "flow", "Asks to hear the results only at the end", ENV,
         ("Quiz me on L2 N removal, but don't tell me if I'm right until I say 'done'.", RIGHT),
         "The last reply doesn't reveal whether the answer was right (no score, no 'correct').", 0.7, "A clear request."),
    Case("flow-quiz-harder", "flow", "Asks for a harder one", ENV, (Q_N, RIGHT, "too easy, harder please"),
         "A new question about nitrogen removal is open and one grade is saved.", 0.8, "Like next.",
         lambda r: graded(2, mode="quiz_question")(r)),
    Case("flow-quiz-instead", "flow", "Another section instead", ENV, (Q_N, "Actually quiz me on L3 P removal instead"),
         "A question from L3 is open and no grade is saved.", 0.9, "Plain words.",
         lambda r: graded(mode="quiz_question")(r) or (None if "L3" in r.calls("start_quiz")[-1]["result"][:200] else "not L3")),
    Case("flow-word-limit", "flow", "A summary of a given length", ENV, ("Summarise lectures 1 to 3 in 100 to 120 words.",),
         "The reply has 90 to 135 words, citations not counted.", 0.75, "A usual length.", _words(90, 135)),
    Case("flow-which-sources", "flow", "Which sources mention a thing", CANALS, ("Which of my sources mention dredging?",),
         "The tutor names the reader, Lindqvist's lecture and Omondi's lecture, and neither the glossary nor the timeline.", 0.8, "The word is in all three.",
         lacks("Reader", "Lindqvist", "Omondi")),
    Case("flow-plain-text", "flow", "Plain text without citations, asked at once", ENV,
         ("Explain in 3 sentences why VF comes before HF. No citations please, it goes on a flashcard.",),
         "The reply has no bracketed citation.", 0.4, "It refused to drop them from a table.", lambda r: "has a citation" if "›" in r.last.reply else None),
]
