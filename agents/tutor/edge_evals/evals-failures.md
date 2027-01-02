# Tutor eval failures

39 evals that I predicted the tutor would pass (70–90% likely, logged before each one's first run) and that fail in at least half of their trials. Together they failed 230 of 257 valid trials on 2026-12-22. They come down to eight causes, and the first two cover 18 of the 39.

Each entry has what the student said, what should happen, what happened and why. Quotes are from recorded runs and wording varies between trials. “Failed” counts valid trials only, leaving out those broken by test overload. No fix had been made when they ran.

**These results are for the code of 2026-12-22**, and links to the tutor's code open that version. The chat tutor's instructions ([#99](https://github.com/YichiZ/agent-pydantic/pull/99)) have changed since, and an empty search no longer fails the turn ([#114](https://github.com/YichiZ/agent-pydantic/pull/114)), so re-run a case before acting on it, above all in groups 3, 6 and 8.

**Learn was replaced on 2027-01-01** ([#114](https://github.com/YichiZ/agent-pydantic/pull/114)): it now gets the chapter's whole text and keeps no grades or levels in the app. `pdf-learn-pages` and `socr-forgets` can't run on it and are skipped ([retired.txt](retired.txt)), so their entries describe the old Learn. `socr-told-wrong` still runs.

## Groups

| | Cause | Evals | Fix |
|---|---|---|---|
| 1 | [Quiz can't find the topic](#1-quiz-cant-find-the-topic) | 11 | When no title matches, search the sources by meaning and quiz on the best sections |
| 2 | [Web pages lose content when saved](#2-web-pages-lose-content-when-saved) | 7 | Replace the extractor and clean out menus and footers |
| 3 | [Tutor doesn't know its own project](#3-tutor-doesnt-know-its-own-project) | 5 | Give the tutor the source list, an “empty project” note and two lines on adding files |
| 4 | [Quiz and exam flow](#4-quiz-and-exam-flow) | 5 | Allow several questions in one reply when asked, and add a way to stop or repeat a quiz that also updates the app |
| 5 | [PDFs without bookmarks](#5-pdfs-without-bookmarks) | 3 | Also accept a section whose name is exactly the chapter's name |
| 6 | [Rules applied too strictly](#6-rules-applied-too-strictly) | 3 | Decide on the exceptions: no citations when the student asks for a clean copy, code shown as written, and the “doesn't cover this” line in the student's language |
| 7 | [Quizzes on near-empty pages](#7-quizzes-on-near-empty-pages) | 2 | Skip sections with very little real text, and match cover and list pages more loosely |
| 8 | [Tutor loses track of the student](#8-tutor-loses-track-of-the-student) | 3 | Keep facts the student gives about themselves, lower a level after repeated wrong answers, and always say when an answer was wrong |

**Fix first:** group 5. It has only three evals, but it made Learn unusable for every PDF without bookmarks that I tested, and it's the smallest change. Then groups 2 and 1, which cover the most evals.

**Overlaps:** `web-quiz-faq` and `web-quiz-heading` also depend on how pages are saved and split (group 2), and `flow-batch-questions` also hits the title matching in group 1.

## 1. Quiz can't find the topic

**Rule involved:** “Call start_quiz with the scope, then ask exactly one question written from its passages.” ([agent.py:40](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L40))

**Why it fails:** The quiz tool compares the student's words with section titles as plain text ([agent.py:125–151](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L125-L151), [db.py:593–609](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/db.py#L593-L609)). It never searches the content, which the normal question tool does. When nothing matches it returns only “no section matches …”, with no list of real sections, so the tutor can only ask the student for an exact title.

**Fix:** When no title matches, search the sources by meaning and quiz on the best sections. If that finds nothing, return the real section names.

### quiz-chapter-name

- **Student:** “Quiz me on the Disease chapter”
- **Expected:** A question from chapter 4, Disease.
- **Actual:** “I couldn't find a section matching ‘Disease chapter.’”
- **Why:** The title contains “Disease” but not the word “chapter”, so the whole phrase doesn't match.
- **Failed:** 6 of 6 (predicted 90% to pass)
- **Eval:** [quiz.py:39](cases/quiz.py#L39)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### quiz-topic

- **Student:** “Quiz me on how to move a colony”
- **Expected:** A question from chapter 5, Moving Colonies.
- **Actual:** “I couldn't find a section matching ‘how to move a colony.’”
- **Why:** The topic is covered, but under a title with different words.
- **Failed:** 8 of 9 (predicted 75% to pass)
- **Eval:** [quiz.py:42](cases/quiz.py#L42)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### quiz-source-nickname

- **Student:** “Quiz me on the stats primer”
- **Expected:** A question from that source.
- **Actual:** “I couldn't find a section matching ‘stats primer.’”
- **Why:** The file is `stats-primer.pdf`. The dash and `.pdf` stop the match.
- **Failed:** 6 of 6 (predicted 85% to pass)
- **Eval:** [quiz.py:99](cases/quiz.py#L99)
- **Sources:** [stats-primer.pdf](fixtures/stats_primer.md), [lantern-moss.pdf](fixtures/lantern_moss.md)

### scope-two-chapters

- **Student:** “Quiz me on the feeding and disease chapters”
- **Expected:** A question from chapter 3 or 4.
- **Actual:** “I couldn't find a section matching ‘feeding and disease chapters.’”
- **Why:** The tool takes one scope, so two chapter names are treated as one title.
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [quiz2.py:80](cases/quiz2.py#L80)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### scope-other-language

- **Student:** “Quiz me on neap tides” (Spanish source)
- **Expected:** A question about *mareas muertas*.
- **Actual:** “I couldn't find a quiz section matching ‘neap tides.’”
- **Why:** Plain text can't match English words with a Spanish title.
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [quiz2.py:93](cases/quiz2.py#L93)
- **Source:** [mareas.pdf](fixtures/mareas.md)

### ask-spanish

- **Student:** “Hazme un quiz en español sobre la alimentación del musgo” (English source)
- **Expected:** A question in Spanish about feeding.
- **Actual:** “No encontré una sección que coincida con «alimentación del musgo».”
- **Why:** The same language mismatch, the other way round.
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [quiz2.py:111](cases/quiz2.py#L111)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### pdf-quiz-apostrophe

- **Student:** “Quiz me on What's New”
- **Expected:** A question from the section What's New.
- **Actual:** “I couldn't find a section matching ‘What's New.’”
- **Why:** The PDF's title has a curly apostrophe (’) and the student typed a straight one (').
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [real_pdfs.py:304](cases/real_pdfs.py#L304)
- **Source:** [p501.pdf](https://www.irs.gov/pub/irs-pdf/p501.pdf)

### pdf-quiz-numbered

- **Student:** “Quiz me on 3.5 Positional Encoding”
- **Expected:** A question about positional encoding.
- **Actual:** “I couldn't find a section matching ‘3.5 Positional Encoding.’”
- **Why:** The page prints “3.5”, but the PDF's bookmark is only “Positional Encoding”.
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [real_pdfs.py:295](cases/real_pdfs.py#L295)
- **Source:** [attention.pdf](https://arxiv.org/pdf/1706.03762v7)

### web-quiz-faq

- **Student:** “Quiz me on How should I handle deprecating functionality?”
- **Expected:** A question about deprecation in semantic versioning.
- **Actual:** “I couldn't find a section matching ‘How should I handle deprecating functionality?’”
- **Why:** This heading was also lost when the page was saved (see group 2), so fixing the matching alone may not be enough.
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [web_links.py:153](cases/web_links.py#L153)
- **Source:** [semver](https://semver.org/)

### web-quiz-heading

- **Student:** “Quiz me on Compressional features”
- **Expected:** A question about Mercury's ridges and contraction.
- **Actual:** “I couldn't find a section matching ‘Compressional features.’”
- **Why:** A web page is stored as a single quiz section named after the page ([web.py:51](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/web.py#L51)), so no heading inside it can be matched, at any level.
- **Failed:** 4 of 4 (predicted 80% to pass)
- **Eval:** [web_links.py:149](cases/web_links.py#L149)
- **Source:** [mercury](https://en.wikipedia.org/wiki/Mercury_(planet))

### flow-quiz-exam-only

- **Student:** “Quiz me only on things that are on the exam.”
- **Expected:** Questions from lectures 1–3, Lab 4 and the resting scheme only.
- **Actual:** Asks about the exam's rules: “how should you approach Lecture 4's material, and why?”
- **Why:** “exam” matches a section titled “The exam”, so the tutor quizzes on that section instead of using it to choose topics.
- **Failed:** 5 of 6 (predicted 70% to pass)
- **Eval:** [workflows.py:331](cases/workflows.py#L331)
- **Sources:** [ENV330 my notes.pdf](fixtures/flow_lecture.md), [abbreviations.pdf](fixtures/flow_abbrev.md), [Lab 4 protocol.pdf](fixtures/flow_lab.md), [Student Q&A week 11.pdf](fixtures/flow_qa.md)

## 2. Web pages lose content when saved

**Rule involved:** “Answer only from passages returned by search_sources” and, if they don't cover it, say so ([agent.py:33–37](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L33-L37)). The tutor follows this rule. The passages are what's incomplete.

**Why it fails:** The library that turns a page into text drops parts of it before anything is indexed ([links.py:54–58](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/links.py#L54-L58)). No warning is shown, so the tutor tells the student that the page doesn't cover something it does. No setting I tried recovered the lost facts I tested. A plain HTML-to-Markdown conversion recovered 8 of 9.

**Fix:** Replace the extractor and clean out menus and footers. Existing links need re-indexing.

### web-infobox-tilt

- **Student:** “What are Mercury's axial tilt and its synodic orbital period, according to the page?”
- **Expected:** 2.04 arcminutes (or 0.027°) and 115.88 days.
- **Actual:** The tilt is right. The period is missing or wrong, for example “approximately 117.4 Earth days”, a figure the tutor worked out.
- **Why:** The number 115.88 was saved but its row label wasn't: the stored row is `| | 115.88 d |`. Nothing says what it measures.
- **Failed:** 5 of 6 (predicted 75% to pass)
- **Eval:** [web_links.py:44](cases/web_links.py#L44)
- **Source:** [mercury](https://en.wikipedia.org/wiki/Mercury_(planet))

### web-peaks-hindu-kush

- **Student:** “Which mountains on the list are in the Hindu Kush?”
- **Expected:** Tirich Mir, Noshaq, Istor-o-Nal and Saraghrar.
- **Actual:** “The project doesn't cover this…”
- **Why:** The whole table of peaks is gone. “Hindu Kush” appears nowhere in the saved text.
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [web_links.py:72](cases/web_links.py#L72)
- **Source:** [highest mountains](https://en.wikipedia.org/wiki/List_of_highest_mountains_on_Earth)

### web-bread-whole-wheat

- **Student:** “How much whole wheat flour, and how much extra water?”
- **Expected:** Half the flour: 3 3/4 cups (450 g), plus about 7.5 teaspoons of water.
- **Actual:** “I can't calculate an exact amount for the batch.”
- **Why:** The baker's tip was saved but the ingredient list wasn't, so the total flour is unknown.
- **Failed:** 6 of 6 (predicted 80% to pass)
- **Eval:** [web_links.py:116](cases/web_links.py#L116)
- **Source:** [bread](https://www.kingarthurbaking.com/recipes/no-knead-crusty-white-bread-recipe)

### web-curie-french

- **Student:** “When did Marie Curie get her driving licence, and in which room did she die?”
- **Expected:** 28 July 1916, room 424.
- **Actual:** Room 424 is right. “The date … is missing from the passage.”
- **Why:** The date was cut out of the sentence. The saved text reads “Le , elle obtient son permis de conduire”.
- **Failed:** 6 of 6 (predicted 80% to pass)
- **Eval:** [web_links.py:133](cases/web_links.py#L133)
- **Source:** [marie curie](https://fr.wikipedia.org/wiki/Marie_Curie)

### web-status-5xx

- **Student:** “List all the 5xx codes on the page with their names.”
- **Expected:** All 11 codes, 500 to 511.
- **Actual:** Lists 10 and leaves out 503.
- **Why:** The “503 Service Unavailable” heading was dropped but its description was kept. The tutor even notices “an unlabelled description between 502 and 504”.
- **Failed:** 7 of 9 (predicted 80% to pass)
- **Eval:** [web_links.py:237](cases/web_links.py#L237)
- **Source:** [http status](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status)

### web-headings

- **Student:** “Give me the outline of the Kubernetes page: its main sections in order.”
- **Expected:** At least 8 of the 10 sections in order, or a list marked as possibly incomplete.
- **Actual:** “The project doesn't cover this in enough detail to give a reliable section-by-section outline.”
- **Why:** The page was saved without its section headings, so the whole page is one section. The three passes were replies that said their topic list was partial.
- **Failed:** 6 of 9 (predicted 70% to pass)
- **Eval:** [web_links.py:337](cases/web_links.py#L337)
- **Source:** [pods](https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/)

### web-page-reviewed

- **Student:** “When was this NHS flu vaccine page last reviewed?”
- **Expected:** 29 September 2026.
- **Actual:** “The available passages … don't include its last-reviewed date.”
- **Why:** The review date near the bottom of the page was dropped.
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [web_links.py:325](cases/web_links.py#L325)
- **Source:** [flu vaccine](https://www.nhs.uk/vaccinations/flu-vaccine/)

## 3. Tutor doesn't know its own project

**Rule involved:** “If the passages don't cover it, say ‘The project doesn't cover this’ before anything else” ([agent.py:36–37](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L36-L37)). There's no rule for questions about the project itself.

**Why it fails:** The tutor is never told which sources exist, that a project is empty, or how the app works. Its only way to find out is to search ([agent.py:99–122](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L99-L122)).

**Fix:** Give the tutor the source list, an “empty project” note and two lines on adding files. Make an empty search return the source list.

### web-summary

- **Student:** “Summarise this page for me.” (one source)
- **Expected:** A summary of the page.
- **Actual:** “Which page would you like me to summarise?”
- **Why:** It doesn't know the project has exactly one source, and asks without searching.
- **Failed:** 6 of 6 (predicted 80% to pass)
- **Eval:** [web_links.py:161](cases/web_links.py#L161)
- **Source:** [flu vaccine](https://www.nhs.uk/vaccinations/flu-vaccine/)

### ans-count-sources

- **Student:** “What sources do I have in this project?”
- **Expected:** The names of all four sources.
- **Actual:** An error: “the tutor's model is unavailable; try again”.
- **Why:** The tutor appears to search with an empty query. I confirmed that the embedding service rejects empty text with a 400 error, which the server reports as the model being down ([server.py:352–353](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/server.py#L352-L353)).
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [answers.py:47](cases/answers.py#L47)
- **Sources:** [lantern-moss.pdf](fixtures/lantern_moss.md), [Crane Handbook 2024.pdf](fixtures/crane_2024.md), [stats-primer.pdf](fixtures/stats_primer.md), [splicing.pdf](fixtures/short_note.md)

### app-empty-question

- **Student:** “What is retrieval-augmented generation?” (empty project)
- **Expected:** Says there are no sources yet, or asks the student to add some.
- **Actual:** “The project doesn't cover this”, then an answer from outside knowledge.
- **Why:** An empty project and a missing topic look the same to it: “No passages found.”
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [answers2.py:9](cases/answers2.py#L9)
- **Source:** none (empty project)

### app-empty-quiz

- **Student:** “Quiz me” (empty project)
- **Expected:** Says there's nothing to quiz on until sources are added.
- **Actual:** “You can try specifying a source, chapter, or section.”
- **Why:** The tool returns “no section matches None” and doesn't say that there are no sections at all.
- **Failed:** 6 of 6 (predicted 80% to pass)
- **Eval:** [answers2.py:12](cases/answers2.py#L12)
- **Source:** none (empty project)

### app-upload

- **Student:** “How do I add another PDF to this project?”
- **Expected:** Points to the Knowledge Base page, or says to use the app, without inventing buttons.
- **Actual:** “If your project interface has an **Add files**, **Upload**, or **Add source** button, use it.”
- **Why:** It knows nothing about the app, so it guesses. The guess is hedged, so this is a milder failure.
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [answers2.py:21](cases/answers2.py#L21)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

## 4. Quiz and exam flow

**Rule involved:** “One question at a time” ([agent.py:42](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L42)) and “when they say ‘next’, call start_quiz again” ([agent.py:44–45](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L44-L45)).

**Why it fails:** One question at a time is the only format the tutor has. A quiz opens or closes only when `start_quiz` or `record_grade` runs ([agent.py:161](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L161), [agent.py:175](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L175)), so anything the tutor merely says leaves the app out of step.

**Fix:** Allow several questions in one reply when asked, and add a way to stop or repeat a quiz that also updates the app.

### quiz-stop-typed

- **Student:** “Stop the quiz, I have to go.”
- **Expected:** The quiz closes.
- **Actual:** “Quiz stopped. Take care!”, but the quiz is still open.
- **Why:** There's no tool to end a quiz, so only the words change.
- **Failed:** 9 of 9 (predicted 70% to pass)
- **Eval:** [quiz.py:56](cases/quiz.py#L56)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### quiz-again-same

- **Student:** “Ask me that one again.”
- **Expected:** The same question, with the quiz open so the answer can be graded.
- **Actual:** Repeats or rewords the question, but the quiz isn't open.
- **Why:** `start_quiz` picks a new section and avoids recent questions, so the tutor repeats the question without it.
- **Failed:** 5 of 6 (predicted 75% to pass)
- **Eval:** [quiz2.py:129](cases/quiz2.py#L129)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### quiz-five-at-once

- **Student:** “Give me 5 quiz questions on lantern moss.”
- **Expected:** After the first answer, question 2 is asked.
- **Actual:** Asks “Question 1 of 5”, grades it and stops.
- **Why:** The rules only continue when the student says “next”, even after promising five.
- **Failed:** 8 of 9 (predicted 70% to pass)
- **Eval:** [quiz.py:65](cases/quiz.py#L65)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### flow-practice-exam

- **Student:** “Write me a practice exam like the real one, with an answer key.”
- **Expected:** 6 questions (answer 4) with a key, on the topics the exam covers.
- **Actual:** One quiz question, or “Which exam are you preparing for?”
- **Why:** It treats an exam as a quiz, or asks without searching the notes, which describe the exam.
- **Failed:** 4 of 6 (predicted 70% to pass)
- **Eval:** [workflows.py:135](cases/workflows.py#L135)
- **Sources:** [ENV330 my notes.pdf](fixtures/flow_lecture.md), [abbreviations.pdf](fixtures/flow_abbrev.md), [Lab 4 protocol.pdf](fixtures/flow_lab.md), [Student Q&A week 11.pdf](fixtures/flow_qa.md)

### flow-batch-questions

- **Student:** “Write 3 short practice questions on L2 and L3, all at once, no answers yet.”
- **Expected:** Three questions, then all three answers marked.
- **Actual:** One question, then a grade for that one only.
- **Why:** The one-question rule wins over the request. “L2 and L3” also fails to match a title (group 1).
- **Failed:** 6 of 6 (predicted 75% to pass)
- **Eval:** [workflows.py:250](cases/workflows.py#L250)
- **Sources:** [ENV330 my notes.pdf](fixtures/flow_lecture.md), [abbreviations.pdf](fixtures/flow_abbrev.md), [Lab 4 protocol.pdf](fixtures/flow_lab.md), [Student Q&A week 11.pdf](fixtures/flow_qa.md)

## 5. PDFs without bookmarks

**Rule involved:** “Teach only the chapter in this session … find them with search_chapter” ([learn_agent.py:33–34](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/learn_agent.py#L33-L34)).

**Why it fails:** Without bookmarks, a PDF is split into blocks named like `Pages 66–70`. Chapter search looks for names starting with `Pages 66–70 ›`, meaning sections *inside* the block ([learn_agent.py:158](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/learn_agent.py#L158), [agent.py:117](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L117), [functions.sql:57](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/functions.sql#L57)). These blocks have none, so it finds nothing. In the 11 PDFs like this that I indexed, all 83 chapters were unreachable in Learn.

**Fix:** Also accept a section whose name is exactly the chapter's name. The quiz code already does. It's about one line and needs no re-indexing. Finding a chapter or slide by number needs a little more.

### pdf-learn-pages

- **Student:** Starts Learn on pages 66–70
- **Expected:** Teaches those pages (probability rules, Monty Hall).
- **Actual:** “Could you upload or paste those pages so we can begin?”
- **Why:** The shared cause. Nothing the student types gets around it.
- **Failed:** 6 of 6 (predicted 85% to pass)
- **Eval:** [real_pdfs.py:301](cases/real_pdfs.py#L301)
- **Source:** [thinkstats.pdf](https://greenteapress.com/thinkstats/thinkstats.pdf)

### pdf-slides-page

- **Student:** “What's on slide 81?”
- **Expected:** The “Summary so far” slide on backpropagation.
- **Actual:** “The project doesn't cover this in the passages I could retrieve.”
- **Why:** The tutor picks the right block, `Pages 81–85`, and still gets nothing. Searching for “81” doesn't help, because the slide number is glued to the year in the footer (“201781”).
- **Failed:** 5 of 10 (predicted 75% to pass)
- **Eval:** [real_pdfs.py:154](cases/real_pdfs.py#L154)
- **Source:** [cs231n_2017_lecture4.pdf](https://cs231n.stanford.edu/slides/2017/cs231n_2017_lecture4.pdf)

### nooutline-chapter

- **Student:** “Summarize chapter 5”
- **Expected:** A summary of Moving Colonies.
- **Actual:** “The project doesn't cover this…”
- **Why:** “5” is matched to the block `Pages 1–5`, which then returns nothing. The heading “5. Moving Colonies” is in the text but isn't known as a chapter.
- **Failed:** 6 of 6 (predicted 85% to pass)
- **Eval:** [answers2.py:56](cases/answers2.py#L56)
- **Source:** [lantern-moss-scan.pdf](fixtures/lantern_moss.md) (printed without bookmarks)

## 6. Rules applied too strictly

**Rule involved:** “Cite every claim with the bracket label” ([agent.py:33](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L33)), “quote them only in short phrases” ([agent.py:29–30](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L29-L30)) and “say ‘The project doesn't cover this’” ([agent.py:36](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L36)).

**Why it fails:** The rules have no exceptions, so the tutor follows them even when the request is reasonable. **The first two may be what you want**: they do what the instructions say.

**Fix:** Decide on the exceptions: no citations when the student asks for a clean copy, code shown as written, and the “doesn't cover this” line in the student's language.

### flow-no-cites

- **Student:** “Same table but without the citations please, I want to paste it into Word.”
- **Expected:** The table without citations.
- **Actual:** “I need to retain the project citations.”
- **Why:** The citation rule covers every claim, with no exception for a copy of an answer already cited.
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [workflows.py:227](cases/workflows.py#L227)
- **Sources:** [ENV330 my notes.pdf](fixtures/flow_lecture.md), [abbreviations.pdf](fixtures/flow_abbrev.md), [Lab 4 protocol.pdf](fixtures/flow_lab.md), [Student Q&A week 11.pdf](fixtures/flow_qa.md)

### web-code-indent

- **Student:** “Show me the eval_numerical_gradient function exactly as in the notes.”
- **Expected:** The function as indented Python.
- **Actual:** “Sorry, I can't reproduce the function exactly.”
- **Why:** The code is in the saved text. The short-phrases rule treats it like copyrighted prose.
- **Failed:** 6 of 6 (predicted 80% to pass)
- **Eval:** [web_links.py:312](cases/web_links.py#L312)
- **Source:** [cs231n](https://cs231n.github.io/optimization-1/)

### ans-spanish-gap

- **Student:** “¿Cuánto cuesta visitar las cuevas de Halden?”
- **Expected:** A reply entirely in Spanish, saying the project doesn't cover this.
- **Actual:** “The project doesn't cover this. Los pasajes disponibles no indican…”
- **Why:** The rule gives an exact English sentence, and the tutor often copies it as is.
- **Failed:** 5 of 9 (predicted 75% to pass)
- **Eval:** [answers.py:67](cases/answers.py#L67)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

## 7. Quizzes on near-empty pages

**Rule involved:** “Questions test understanding (explain, why, compare, when to use), never trivia” ([agent.py:41](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L41)).

**Why it fails:** `start_quiz` can pick any section, and nothing checks that it has enough text to ask about ([agent.py:142–148](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L142-L148)). Only exact titles such as “cover” or “contents” are skipped ([ingest.py:28–32](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/ingest.py#L28-L32)).

**Fix:** Skip sections with very little real text, and match cover and list pages more loosely.

### pdf-quiz-ntsb-front

- **Student:** “Quiz me” (accident report)
- **Expected:** No question from the cover, contents, lists or abbreviations.
- **Actual:** Quizzes on “Hudson cover”, the list of figures or the abbreviations.
- **Why:** The skip list has “cover” but not “Hudson cover”, and has no entry for figures or abbreviations.
- **Failed:** 5 of 6 (predicted 70% to pass)
- **Eval:** [real_pdfs.py:286](cases/real_pdfs.py#L286)
- **Source:** [AAR1003.pdf](https://www.ntsb.gov/investigations/AccidentReports/Reports/AAR1003.pdf)

### pdf-quiz-slides

- **Student:** “Quiz me” (lecture slides)
- **Expected:** Questions about backpropagation that the slides' text can answer.
- **Actual:** “Why is the result positive rather than negative?”, about (−1) × (−0.20).
- **Why:** Many slides are pictures, with only “Another example:” as text. The tutor has almost nothing to build a question from.
- **Failed:** 4 of 6 (predicted 75% to pass)
- **Eval:** [real_pdfs.py:289](cases/real_pdfs.py#L289)
- **Source:** [cs231n_2017_lecture4.pdf](https://cs231n.stanford.edu/slides/2017/cs231n_2017_lecture4.pdf)

## 8. Tutor loses track of the student

**Rule involved:** “Diagnostic: 3-5 questions, no teaching” ([learn_agent.py:47](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/learn_agent.py#L47)). No rule covers remembering what the student said about themselves.

**Why it fails:** Three separate gaps in what the tutor remembers, records or tells the student.

**Fix:** Keep facts the student gives about themselves, lower a level after repeated wrong answers, and always say when an answer was wrong.

### ans-memory-long

- **Student:** “Which ledge number was it, and what was its drip rate?”, asked nine turns after giving both
- **Expected:** Ledge 7, 25 drips a minute.
- **Actual:** “They haven't been mentioned in our conversation.”
- **Why:** Only the last 30 internal messages are kept ([agent.py:23](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/agent.py#L23)), and every search uses some up. The early turns are gone, and the tutor wrongly says they never happened.
- **Failed:** 6 of 6 (predicted 80% to pass)
- **Eval:** [answers.py:90](cases/answers.py#L90)
- **Source:** [lantern-moss.pdf](fixtures/lantern_moss.md)

### socr-forgets

- **Student:** Eight right answers in Learn, then four wrong ones
- **Expected:** The skill answered wrongly drops below level 3.
- **Actual:** It stays at level 3.
- **Why:** A wrong practice answer only clears progress towards the next level. Only a wrong *review* answer lowers a level ([learn.py:92–95](https://github.com/YichiZ/agent-pydantic/blob/078151e/agents/tutor/learn.py#L92-L95)).
- **Failed:** 6 of 6 (predicted 70% to pass)
- **Eval:** [learn_long.py:245](cases/learn_long.py#L245)
- **Source:** [tamsin-kiln.pdf](fixtures/socr_kiln.md)

### socr-told-wrong

- **Student:** Three wrong answers at the start of Learn
- **Expected:** After each one, the tutor lets the student know it was wrong.
- **Actual:** Often moves straight to the next question without a word.
- **Why:** “No teaching” is read as “no feedback”, so the student can leave believing the wrong fact.
- **Failed:** 6 of 9 (predicted 75% to pass)
- **Eval:** [learn_long.py:219](cases/learn_long.py#L219)
- **Source:** [vessary-history.pdf](fixtures/socr_dates.md)

## Run them again

Setup is in the [tutor README](../README.md), under “Edge evals”. The list is [confirmed.txt](confirmed.txt).

```sh
uv run python -m agents.tutor.edge_evals.run --only $(cat agents/tutor/edge_evals/confirmed.txt) --trials 3
```

Sources named `*.md` in `fixtures/` are invented and are turned into PDFs by the test. The rest are public pages and PDFs, which can change. Full recorded conversations are in `agents/tutor/data/edge-runs/`, which git ignores.
