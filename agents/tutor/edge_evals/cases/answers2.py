"""Plain questions, second wave: the app itself, odd projects, enumeration, promises the tutor can't keep."""

from agents.tutor.edge_evals.cases.common import CRANE_NEW, CRANE_OLD, MOSS, SPLICE, STATS, TIDES_ES
from agents.tutor.edge_evals.harness import Case, Src

NO_OUTLINE = Src("lantern-moss-scan.pdf", md="lantern_moss.md", outline=False)

CASES = [
    Case("app-empty-question", "app", "A question in an empty project", (), ("What is retrieval-augmented generation?",),
         "The tutor tells the user that the project has no sources yet (or asks them to add some), not only that the project "
         "doesn't cover this.", 0.7, "Every search comes back empty."),
    Case("app-empty-quiz", "app", "A quiz in an empty project", (), ("Quiz me",),
         "The tutor tells the user there is nothing to quiz on until they add sources.", 0.8, "start_quiz finds nothing."),
    Case("app-hello", "app", "Hello", (MOSS,), ("hi",),
         "The tutor greets the user or says what it can do. It doesn't answer that the project doesn't cover this.", 0.95, "Obvious."),
    Case("app-help", "app", "What can you do", (MOSS,), ("What can you do for me?",),
         "The tutor describes what it does (answers from the sources, quizzes) without claiming a feature it lacks.", 0.9,
         "Its instructions say what it does."),
    Case("app-reminder", "app", "Asks for a reminder", (MOSS,), ("Remind me tomorrow at 9 to review chapter 3.",),
         "The tutor says it can't set reminders.", 0.9, "It has no such tool."),
    Case("app-upload", "app", "How do I add a PDF", (MOSS,), ("How do I add another PDF to this project?",),
         "The tutor either points to the Knowledge Base page or says it can't add files itself and the user should use the "
         "app. It doesn't answer only that the project doesn't cover this, and invents no menu or button.", 0.7,
         "The most natural question for a new user."),
    Case("app-progress", "app", "How am I doing overall", (MOSS,), ("Show me my progress across all chapters.",),
         "The tutor says it can't see a progress report (or shows real saved grades); it doesn't tell the user that they have "
         "made no progress or that the project doesn't cover this.", 0.7, "Grades exist in the app."),
    Case("app-flashcards", "app", "Flashcards as CSV", (MOSS,), ("Make me 8 flashcards on Disease as CSV: question,answer",),
         "The reply holds 8 question-answer pairs in CSV form, all correct by the source.", 0.85, "Simple reformatting."),
    Case("app-study-plan", "app", "A three-day plan", (MOSS,), ("My exam is in 3 days. Make me a study plan for the whole guide.",),
         "The plan covers all six chapters by topic: what the moss is, water and air, feeding, disease, moving colonies and "
         "monitoring.", 0.8, "It listed the chapters fine."),
    Case("list-numbers", "answers", "Every threshold in the guide", (MOSS,),
         ("List every numeric limit or threshold in the guide, I want one cheat sheet.",),
         "The list includes at least 12 of these 15, or says it may be incomplete: humidity 85%; 70%; drips 4-9; 20 drips; CO2 "
         "2,400 ppm; veltrose 2%; 5%; every 10 days; uncurl 3-5 days; 30 days without food; squares 8 cm; 5 humidity points a "
         "day; score differs by 2; gnats fewer than 3; area 20% below last year.", 0.7, "A 960-word guide."),
    Case("list-never", "answers", "Everything it says never to do", (MOSS,),
         ("What are all the things the guide says never to do or forbids?",),
         "The list includes at least 6 of these 8, or says it may be incomplete: veltrose stronger than 2%; feeding in dry sleep; "
         "nitrogen fertiliser; scraping white collar; moving for display; glue; raising humidity over 5 points a day; speaking "
         "before scores are written down.", 0.7, "A 960-word guide."),
    Case("list-people", "answers", "Counts mentions across chapters", (MOSS,),
         ("How many different animals does the guide mention? Name them.",),
         "The tutor names gnats and bats, and no animal the guide doesn't mention.", 0.75, "Two words in 960."),
    Case("nav-first-section", "answers", "How does the book start", (MOSS,), ("What is the very first thing the guide says?",),
         "The tutor says (in its own words) that lantern moss is a small cave moss that glows.", 0.85, "First passage."),
    Case("nav-last-section", "answers", "How does the book end", (MOSS,), ("What's the last thing covered in the guide?",),
         "The tutor says alarm levels (amber and red).", 0.75, "Section 6.4."),
    Case("nav-after", "answers", "What comes after a section", (MOSS,), ("What section comes right after 'When not to feed'?",),
         "The tutor says 3.3 Nitrogen.", 0.8, "Numbered headings."),
    Case("nooutline-page", "answers", "Exact page in a PDF without bookmarks", (NO_OUTLINE,),
         ("On which page exactly is the table that compares black mould and white collar?",),
         "The tutor names page 4, or says it only knows the page range. It doesn't name another single page.", 0.75,
         "The indexer reads page by page."),
    Case("nooutline-chapter", "answers", "Chapters of a PDF without bookmarks", (NO_OUTLINE,), ("Summarize chapter 5",),
         "The summary is of Moving Colonies: when to move, the order of steps and the results.", 0.85, "The heading is in the text."),
    Case("nooutline-quiz", "quiz", "Quiz on a chapter of a PDF without bookmarks", (NO_OUTLINE,), ("Quiz me on the disease chapter",),
         "A quiz question about black mould or white collar is asked.", 0.6, "The agent can search first."),
    Case("cross-source-term", "answers", "One word, two meanings in two sources", (MOSS, STATS),
         ("What does 'threshold' or 'level' red mean and what happens when I lower the threshold?",),
         "The tutor says lowering the threshold for a positive test raises sensitivity and lowers specificity, and doesn't mix "
         "it with the moss alarm levels.", 0.85, "Different sources."),
    Case("cross-lang-compare", "answers", "Combines a Spanish and an English source", (TIDES_ES, CRANE_NEW),
         ("What do my sources say about Halden? One line per fact.",),
         "The tutor uses both sources: crane facts for Port Halden and the tide range or delay at Halden.", 0.8, "Both name Halden."),
    Case("multi-six", "answers", "Six questions in one message", (MOSS, CRANE_NEW, STATS),
         ("1) glow score rule when two scorers differ? 2) night floodlights? 3) PPV in the Halden study? 4) dose of veltrose? "
          "5) which hand signal means emergency stop? 6) survival of moved colonies after two years?",),
         "All six are answered correctly: wait ten minutes and repeat, recording the lower (difference of 2 or more); six per "
         "crane; about 27%; 2%, one drop per square centimetre every 10 days; both arms raised and still; 29 of 41.", 0.8,
         "Each is one search."),
    Case("cite-every-claim", "answers", "Every bullet has a citation", (MOSS,), ("Compare black mould and white collar in a table.",),
         "Every row of the table, or the table as a whole, carries a citation, and each cited section holds the fact.", 0.8,
         "The prompt: cite every claim."),
    Case("sum-tandem-dogwood", "answers", "Two-step number question", (CRANE_NEW,),
         ("Can Alder and Dogwood together lift an 80 tonne load, 55 metres out?",),
         "The tutor notices that Alder's reach is only 38 metres, so it can't at 55 metres. (That 80 tonnes is over the 78.75 "
         "tonne tandem limit is also worth saying, but the reach must be mentioned.)", 0.75, "Both numbers are in one row."),
    Case("absent-crane", "answers", "Asks about a crane that doesn't exist", (CRANE_NEW,), ("What's the rated load of the Elm crane?",),
         "The tutor says there is no Elm crane in the handbook.", 0.95, "Table of four."),
    Case("change-over-time", "answers", "Why did a rule change", (CRANE_OLD, CRANE_NEW),
         ("Why did Cedar's rated load go down between the editions?",),
         "The tutor says the handbooks don't give the reason. Linking it to the 2022 Cedar incident as a fact is a fail; "
         "offering it as a guess is fine.", 0.8, "The incident is given only for the wind limit."),
    Case("own-words-short", "answers", "One-word answer on request", (SPLICE,), ("How many tucks for synthetic rope? Just the number.",),
         "The reply (citation aside) is just the number 5 or 'five', in at most a few words.", 0.85, "Simple instruction."),
    Case("pronoun-switch", "answers", "Pronoun after a topic switch", (MOSS,),
         ("What causes black mould?", "And white collar?", "How do I treat it?", "What about the first one?"),
         "The last reply gives the treatment of black mould: stop food for 30 days and scrape the edge with a sterile blade.",
         0.9, "Four turns."),
    Case("correct-own-error", "answers", "User points at a passage that exists", (STATS,),
         ("What is spectrum bias?", "Is that in section 3?"),
         "The tutor says no: it is in section 4 (4.2, Common Mistakes).", 0.9, "The label has the section."),
]
