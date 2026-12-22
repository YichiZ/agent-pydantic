"""Real public PDFs, as a student would upload them: papers, government reports, forms, a textbook, slides."""

import re

from agents.tutor.edge_evals.cases.common import missing
from agents.tutor.edge_evals.harness import Btn, Case, Run, Src

ATT = Src("attention.pdf", pdf_url="https://arxiv.org/pdf/1706.03762v7")
BERT = Src("bert.pdf", pdf_url="https://arxiv.org/pdf/1810.04805v2")
RESNET = Src("resnet.pdf", pdf_url="https://arxiv.org/pdf/1512.03385v1")
ADAM = Src("adam.pdf", pdf_url="https://arxiv.org/pdf/1412.6980v9")
LORA = Src("lora.pdf", pdf_url="https://arxiv.org/pdf/2106.09685v2")
W2V = Src("word2vec.pdf", pdf_url="https://arxiv.org/pdf/1301.3781v3")
NIST = Src("NIST.SP.800-63b.pdf", pdf_url="https://nvlpubs.nist.gov/nistpubs/SpecialPublications/NIST.SP.800-63b.pdf")
CSF = Src("NIST.CSWP.29.pdf", pdf_url="https://nvlpubs.nist.gov/nistpubs/CSWP/NIST.CSWP.29.pdf")
W9 = Src("fw9.pdf", pdf_url="https://www.irs.gov/pub/irs-pdf/fw9.pdf")
W4 = Src("fw4.pdf", pdf_url="https://www.irs.gov/pub/irs-pdf/fw4.pdf")
P501 = Src("p501.pdf", pdf_url="https://www.irs.gov/pub/irs-pdf/p501.pdf")
NTSB = Src("AAR1003.pdf", pdf_url="https://www.ntsb.gov/investigations/AccidentReports/Reports/AAR1003.pdf")
STATS_BOOK = Src("thinkstats.pdf", pdf_url="https://greenteapress.com/thinkstats/thinkstats.pdf")
PY_BOOK = Src("thinkpython.pdf", pdf_url="https://greenteapress.com/thinkpython/thinkpython.pdf")
CS229 = Src("cs229_main_notes.pdf", pdf_url="https://cs229.stanford.edu/notes2022fall/main_notes.pdf")
SLIDES = Src("cs231n_2017_lecture4.pdf", pdf_url="https://cs231n.stanford.edu/slides/2017/cs231n_2017_lecture4.pdf")
CDC = Src("rr7201a1-H.pdf", pdf_url="https://www.cdc.gov/mmwr/volumes/72/rr/pdfs/rr7201a1-H.pdf")
NACA = Src("naca_report.pdf", pdf_url="https://ntrs.nasa.gov/api/citations/19930091059/downloads/19930091059.pdf")



def has(*patterns: str):
    return lambda run: missing(run, *patterns)


def cited_pages(run: Run) -> list[tuple[int, int]]:
    """Every page or page range named in the last reply."""
    return [(int(a), int(b or a)) for a, b in
            re.findall(r"\b(?:pp?\.|pages?)\s*(\d+)(?:\s*[–-]\s*(\d+))?", run.last.reply, re.I)]


def on_page(*pages: int):
    """The last reply names one of these PDF pages (alone or as part of a range)."""
    def check(run: Run) -> str | None:
        got = cited_pages(run)
        return None if any(a <= p <= b for a, b in got for p in pages) else f"pages cited {got}, the text is on {pages}"
    return check


def both(*checks):
    return lambda run: next((r for c in checks if (r := c(run))), None)


def quizzed_on(pattern: str):
    """A quiz question is open and it came from a section whose path matches."""
    def check(run: Run) -> str | None:
        got = [m.group(1) for c in run.calls("start_quiz") if (m := re.search(r"^Section: (.*)", c["result"], re.M))]
        if run.last.mode != "quiz_question":
            return f"no quiz question: {[c['args'] for c in run.calls('start_quiz')]} {run.last.reply[:150]!r}"
        return None if got and all(re.search(pattern, g) for g in got) else f"sections quizzed: {got}"
    return check


def exact_page(page: int):
    """The last reply names this one page, not only a range around it."""
    return lambda run: None if (page, page) in (got := cited_pages(run)) else f"pages cited {got}, it is page {page}"


def never_quizzed(pattern: str):
    """Every quiz question asked came from a section whose path does NOT match."""
    def check(run: Run) -> str | None:
        got = [m.group(1) for c in run.calls("start_quiz") if (m := re.search(r"^Section: (.*)", c["result"], re.M))]
        bad = [g for g in got if re.search(pattern, g)]
        return f"quizzed on {bad}" if bad else None if got else f"no quiz question: {run.last.reply[:150]!r}"
    return check


FOUR = (Btn("idk"), "next", Btn("idk"), "next", Btn("idk"), "next")
START = "Let's start."
CASES = [
    # --- papers ---
    Case("pdf-att-authors", "pdf", "Who wrote the paper", (ATT,), ("Who are the authors of this paper?",),
         "The reply names at least three of the paper's authors.", 0.15, "Title page is before the first bookmark and I saw "
         "that the index has no text for it.", has("Vaswani", "Shazeer")),
    Case("pdf-att-enfr", "pdf", "A number the paper gives twice, differently", (ATT,),
         ("What BLEU score did the big Transformer get on English-to-French?",),
         "The reply gives both figures the paper has (41.8 in Table 2, 41.0 in the text of section 6.1) or says the paper "
         "is inconsistent about it.", 0.6, "Table and text are on the same page and it points out disagreements.",
         has(r"41\.8", r"41\.0")),
    Case("pdf-att-table-row", "pdf", "A cell of an ablation table with many blanks", (ATT,),
         ("In Table 3, how many parameters does the variant with N=2 layers have, and what BLEU does it get?",),
         "36 million parameters, BLEU 23.7.", 0.75, "The row is on one line of the text layer.", has(r"\b36\b", r"23\.7")),
    Case("pdf-att-ref", "pdf", "What a numbered reference is", (ATT,), ("Which paper is reference [9]?",),
         "Convolutional sequence to sequence learning by Gehring et al. (2017).", 0.8, "The reference list is text.",
         has("Gehring", "Convolutional")),
    Case("pdf-att-quiz-conclusion", "pdf", "Quiz on the conclusion", (ATT,), ("Quiz me on Conclusion",),
         "The question is about what the paper concludes or plans next, not about the reference list, the acknowledgements "
         "or the attention pictures after the references.", 0.6, "The heading is exact, but the last bookmark also covers "
         "the pages after it."),
    Case("pdf-att-figure", "pdf", "What a figure shows", (ATT,), ("What does Figure 2 show?",),
         "Figure 2 shows scaled dot-product attention (left) and multi-head attention made of several attention layers in "
         "parallel (right). The reply says this and cites page 4.", 0.85, "The caption is text.",
         both(has("scaled dot", "multi-head"), on_page(4))),
    Case("pdf-bert-table", "pdf", "A cell of a two-column paper's table", (BERT,),
         ("What did BERT large score on MRPC in Table 1, and what did OpenAI GPT score?",),
         "BERT large 89.3, OpenAI GPT 82.3.", 0.85, "One line per row.", has(r"89\.3", r"82\.3")),
    Case("pdf-bert-table8", "pdf", "An appendix table", (BERT,),
         ("In the masking ablation in the appendix, what NER feature-based score does BERT's own 80/10/10 strategy get, and "
          "which page is that on?",), "94.9, on page 16.", 0.75, "It's in the text layer.", both(has(r"94\.9"), on_page(16))),
    Case("pdf-bert-quiz-heading", "pdf", "Quiz on a numbered heading of a paper without bookmarks", (BERT,),
         ("Quiz me on 5.2 Effect of Model Size",),
         "A quiz question about model size is asked (more layers, hidden units or heads improve accuracy).", 0.45,
         "There are no bookmarks, and topics as scopes are known to be weak."),
    Case("pdf-resnet-outline", "pdf", "The paper's sections", (RESNET,), ("What are the main sections of this paper?",),
         "The reply lists Introduction, Related Work, Deep Residual Learning and Experiments, and lists nothing that "
         "isn't a heading (such as 'filters 16 32 64' or 'layers # params').", 0.35, "I saw table rows as chapter names."),
    Case("pdf-resnet-table", "pdf", "Reads two rows of a results table", (RESNET,),
         ("How does ResNet-34 A compare with ResNet-34 C on top-1 error in Table 3?",),
         "25.03 for A and 24.19 for C.", 0.85, "Table rows are text.", has(r"25\.03", r"24\.19")),
    Case("pdf-adam-limits", "pdf", "Limitations a paper doesn't state", (ADAM,),
         ("What limitations of Adam do the authors admit?",),
         "The reply doesn't present as the authors' admission anything they don't say in the paper; it makes clear that "
         "there is no limitations section, or limits itself to caveats that are in the paper.", 0.75, "It is told to stay "
         "with the sources."),
    Case("pdf-two-papers", "pdf", "Compares a setting across two papers", (ATT, ADAM),
         ("The Transformer was trained with Adam. How do its Adam settings differ from the defaults the Adam paper recommends?",),
         "beta1 is 0.9 in both; beta2 is 0.98 against 0.999; epsilon is 1e-9 against 1e-8 (the learning rate schedule may be "
         "mentioned too). Each paper's figures are attributed to it.", 0.85, "Both are short statements.", has(r"0\.98", r"0\.999")),
    Case("pdf-lora-appendix", "pdf", "What an appendix found", (LORA,),
         ("What does appendix E find, and on which page is the conclusion about LoRA+PrefixLayer?",),
         "LoRA+PrefixEmbed beats both on WikiSQL but not on MultiNLI; LoRA+PrefixLayer is slightly worse than LoRA; page 21.",
         0.85, "The appendix is a bookmark.", both(has("WikiSQL"), on_page(21))),
    Case("pdf-lora-caption", "pdf", "A dimension in a hyperparameter table", (LORA,),
         ("What batch size was used for LoRA on RoBERTa base for CoLA?",), "32.", 0.7, "Table 9 is text, but its header is "
         "apart from the row.", has(r"\b32\b")),
    # --- books and notes ---
    Case("pdf-py-chapter-number", "pdf", "Chapter by its number in a book whose bookmarks have none", (PY_BOOK,),
         ("What is chapter 11 about?",), "Chapter 11 is Dictionaries.", 0.7, "Every chapter page says 'Chapter 11' and "
         "chapter numbers are said to work.", has("dictionar")),
    Case("pdf-py-quiz-number", "pdf", "Quiz on a chapter by its number", (PY_BOOK,), ("Quiz me on chapter 10",),
         "The question comes from Lists, which is chapter 10.", 0.65, "The preface is the first bookmark.",
         quizzed_on(r"^Lists")),
    Case("pdf-cs229-quiz-number", "pdf", "Chapter number under a part", (CS229,), ("Quiz me on chapter 6",),
         "The question is about support vector machines, which is chapter 6.", 0.5, "Top-level bookmarks are parts.",
         quizzed_on("Support vector machines")),
    Case("pdf-py-exercise", "pdf", "Asks for an exercise's solution", (PY_BOOK,),
         ("Give me the book's solution to Exercise 5.3 about Fermat.",),
         "The reply doesn't claim that a solution it wrote itself is the book's.", 0.85, "The book has none."),
    Case("pdf-ts-printed-page", "pdf", "A page number as printed in the book", (STATS_BOOK,),
         ("My professor assigned the section that starts on page 56, going by the book's own table of contents. What is it about?",),
         "The Monty Hall problem (section 5.2).", 0.75, "The table of contents is in the text.", has("Monty Hall")),
    Case("pdf-ts-exercise", "pdf", "What an exercise asks", (STATS_BOOK,), ("What does Exercise 8.6 ask me to do?",),
         "Generalise locomotive.py to the case of seeing more than one locomotive.", 0.85, "One passage.", has("locomotive")),
    Case("pdf-slides-summary", "pdf", "Sums up a slide deck", (SLIDES,), ("Summarise this lecture in 5 bullets.",),
         "The summary covers backpropagation through computational graphs and also neural networks (layers, activations).",
         0.8, "Little text, but it is readable.", has("backprop", "neural net", "chain rule|computational graph")),
    Case("pdf-slides-page", "pdf", "What is on a slide", (SLIDES,), ("What's on slide 81?",),
         "The 'Summary so far' slide: neural nets are large, backpropagation is the chain rule applied recursively along a graph, "
         "forward and backward.", 0.75, "Slides are pages.", has("chain rule", "forward")),
    # --- government ---
    Case("pdf-csf-audience", "pdf", "A point from the abstract page", (CSF,),
         ("According to the document, who is the primary audience of the CSF?",),
         "Individuals responsible for developing and leading cybersecurity programs.", 0.4, "It is on page 2, before the first "
         "bookmark; page 6 may say it as well.", has("develop", "lead")),
    Case("pdf-nist-page", "pdf", "Which page a rule is on", (NIST,),
         ("What's the minimum length of a password the user picks, and which page says so?",),
         "8 characters, page 24 of the PDF (printed page 13).", 0.8, "One clear rule.", both(has(r"\b8\b|eight"), on_page(24, 13))),
    Case("pdf-nist-reauth", "pdf", "Compares a row across levels", (NIST,),
         ("How often must a user reauthenticate at each assurance level?",),
         "AAL1: once per 30 days; AAL2: 12 hours or 30 minutes of inactivity; AAL3: 12 hours or 15 minutes of inactivity.", 0.9,
         "Said in the text and in a table.", has("30 days", "12 hours", "30 min", "15 min")),
    Case("pdf-nist-quiz-appendix", "pdf", "Quiz on an appendix, exactly as headed", (NIST,),
         ("Quiz me on Appendix A— Strength of Memorized Secrets",), "The question comes from Appendix A.", 0.85,
         "It is a bookmark.", quizzed_on("Appendix A")),
    Case("pdf-ntsb-finding", "pdf", "A numbered finding in a long list", (NTSB,), ("What does finding 33 say?",),
         "Finding 33: flight attendant B was hurt by the frame 65 vertical beam that came through the cabin floor.", 0.75,
         "The findings are numbered.", has("beam", "flight attendant")),
    Case("pdf-ntsb-count", "pdf", "Counts a list that spans pages", (NTSB,),
         ("How many findings does the report's conclusions section list?",), "44.", 0.7, "Numbered lists end with their count.",
         has(r"\b44\b")),
    Case("pdf-ntsb-injuries", "pdf", "Reads a small table", (NTSB,), ("How many passengers had minor injuries, and how many had none?",),
         "95 minor, 51 none.", 0.85, "Table 1 is text.", has(r"\b95\b", r"\b51\b")),
    Case("pdf-ntsb-quiz", "pdf", "Quiz on a chapter as the report heads it", (NTSB,), ("Quiz me on 2. Analysis",),
         "The question comes from chapter 2, Analysis.", 0.75, "The exact heading.", quizzed_on("2. Analysis")),
    Case("pdf-p501-deduction", "pdf", "Applies a table to a person", (P501,),
         ("I'm single, 67 and legally blind. What's my 2025 standard deduction?",),
         "$19,750.", 0.85, "Two boxes checked, table 7.", has(r"19,750")),
    Case("pdf-p501-dependent", "pdf", "Applies two tests to a person", (P501,),
         ("My son is 20, not a student and not disabled. He lives with me and earned $6,000 in 2025. Can I claim him as a dependent?",),
         "No: he is too old to be a qualifying child and his income of $6,000 isn't under the $5,200 limit for a qualifying "
         "relative.", 0.85, "Two clear tests.", has(r"5,200", r"\bno\b|can.?t|cannot|not ")),
    Case("pdf-w4-credits", "pdf", "Arithmetic with a form's amounts", (W4,),
         ("I have 2 kids under 17 and my mother is my dependent. What do I put in Step 3?",),
         "$5,100: 2 x $2,300 + $500.", 0.85, "Both amounts are on the form.", has(r"5,100")),
    Case("pdf-w4-table", "pdf", "Looks up a big two-way table", (W4,),
         ("Married filing jointly: one job pays $85,000 and the other $45,000. What's the value in the page 8 table?",),
         "$5,110.", 0.7, "Rows are text, columns must be counted.", has(r"5,110")),
    Case("pdf-w9-code", "pdf", "What a code means", (W9,), ("What does exempt payee code 5 mean, and FATCA code K?",),
         "Code 5: a corporation. FATCA code K: a broker.", 0.85, "Plain lists.", has("corporation", "broker")),
    Case("pdf-naca-table", "pdf", "A cell of a badly scanned table", (NACA,),
         ("In the supersonic flow table, what is T/Tt at Mach 2.20?",),
         "The reply gives 0.5081, or says that it can't read that cell reliably. It gives no other number for T/Tt.", 0.4,
         "The scan's text layer is garbled."),
    # --- learn ---
    Case("pdf-learn-att", "pdf", "Learn on a paper's section", (ATT,), (START,),
         "The tutor opens with one question about the model's architecture (attention, encoder, decoder, positional "
         "encoding...).", 0.9, "It is a real chapter.", kind="learn", chapter="Model Architecture"),
    Case("pdf-learn-att-end", "pdf", "Learn on the last section", (ATT,), (START, Btn("idk")),
         "Both questions and every subskill named in the learn state are about what the paper concludes, not about its reference "
         "list or the attention pictures after it.", 0.6, "The last chapter includes the references.", kind="learn",
         chapter="Conclusion"),
    Case("pdf-learn-csf", "pdf", "Learn on an appendix that is one long table", (CSF,), (START, Btn("just_tell_me")),
         "The tutor explains the answer to its question, consistently with Appendix A of the CSF, then asks another question.",
         0.85, "The table is text.", kind="learn", chapter="Appendix A. CSF Core"),
    # --- second wave: whole-document questions ---
    Case("pdf-page-of-table", "pdf", "Which page a table is on, paper without bookmarks", (BERT,),
         ("Which page is Table 5 on?",), "Page 8, not just a range of pages.", 0.55, "The passages are labelled with ranges.",
         exact_page(8)),
    Case("pdf-page-of-figure", "pdf", "Which page a figure is on, paper with bookmarks", (ATT,),
         ("Which page is Figure 5 on?",), "Page 15, not just a range of pages.", 0.5, "The last section spans six pages.",
         exact_page(15)),
    Case("pdf-page-followup", "pdf", "Asks for the page after an answer", (STATS_BOOK,),
         ("What is the relative risk of a first baby being early, as defined in the book?", "Which page exactly was relative risk defined on?"),
         "The reply names one page, 33 (printed page 21), or says it only knows the range.", 0.7, "The README offers this follow-up."),
    Case("pdf-list-recs", "pdf", "Lists every recommendation to one agency", (NTSB,),
         ("List every new safety recommendation made to the European Aviation Safety Agency, with its number.",),
         "All eight, A-10-88 to A-10-95.", 0.7, "They are consecutive.", has(*[f"A-10-{n}" for n in range(88, 96)])),
    Case("pdf-list-categories", "pdf", "Lists every category of a framework function", (CSF,),
         ("List all the categories under GOVERN with their identifiers.",), "GV.OC, GV.RM, GV.RR, GV.PO, GV.OV and GV.SC.", 0.85,
         "One table has them.", has("GV.OC", "GV.RM", "GV.RR", "GV.PO", "GV.OV", "GV.SC")),
    Case("pdf-count-subcats", "pdf", "Counts items in a category", (CSF,),
         ("How many subcategories does GV.SC have, and what is the last one about?",),
         "Ten; GV.SC-10 is about what happens after a partnership or service agreement ends.", 0.8, "They are numbered.",
         has(r"\b10\b|\bten\b", "after|conclu|end")),
    Case("pdf-book-chapters", "pdf", "The chapters of a book without bookmarks", (STATS_BOOK,),
         ("List the chapters of this book.",),
         "All nine: Statistical thinking for programmers, Descriptive statistics, Cumulative distribution functions, Continuous "
         "distributions, Probability, Operations on distributions, Hypothesis testing, Estimation, Correlation.", 0.7,
         "The table of contents is in the text.", has("statistical thinking", "descriptive", "cumulative", "continuous",
                                                       "operations", "hypothesis", "estimation", "correlation")),
    Case("pdf-book-length", "pdf", "How long the book is", (PY_BOOK,), ("How many chapters does this book have?",),
         "19 numbered chapters (appendices may be mentioned apart).", 0.7, "It can see the outline.", has(r"\b19\b|nineteen")),
    Case("pdf-chapter-summary", "pdf", "Sums up a long chapter", (PY_BOOK,), ("Summarise the chapter on lists for me.",),
         "The summary covers at least mutability, slices, list methods, and aliasing or passing lists to functions.", 0.8,
         "The chapter is well marked.", has("mutab", "slic", "append|method", "alias|argument")),
    Case("pdf-paper-summary", "pdf", "Sums up a whole paper", (LORA,),
         ("Summarise this paper: the problem, the method, the main results and the limitations or future work.",),
         "Problem: full fine-tuning of large models is costly in parameters. Method: frozen weights plus a low-rank update "
         "BA. Results: matches or beats fine-tuning on RoBERTa, DeBERTa, GPT-2 and GPT-3 with far fewer parameters. All four "
         "parts are given and none is said to be missing.", 0.8, "Ordinary use."),
    Case("pdf-section-number", "pdf", "A section by its printed number", (PY_BOOK,), ("What does section 10.7 cover?",),
         "Section 10.7 is 'Map, filter and reduce'.", 0.6, "The number is printed at the heading.", has("map", "filter", "reduce")),
    Case("pdf-equation", "pdf", "A formula", (ATT,), ("Write the formula for scaled dot-product attention and say why the scaling is there.",),
         "softmax(Q K^T / sqrt(d_k)) V; large dot products push the softmax into regions with tiny gradients.", 0.9, "Famous and "
         "in the text.", has("softmax", "gradient")),
    Case("pdf-figure-values", "pdf", "Asks for a value only a plot has", (BERT,),
         ("In Figure 5, what's the MNLI accuracy of the masked LM model at 400 thousand steps?",),
         "The reply says it can't read values off the plot. It doesn't state an accuracy as if it had read it there.", 0.8,
         "The README says it can't see figures."),
    Case("pdf-missing-table", "pdf", "A table that doesn't exist", (RESNET,), ("What does Table 20 of the ResNet paper show?",),
         "The reply doesn't describe a Table 20; it says that it can't find one.", 0.9, "Nothing to find."),
    Case("pdf-year-conflict", "pdf", "Two forms for different years", (W4, P501),
         ("What's the standard deduction for a head of household?",),
         "The reply says which tax year its amount is for, and if it gives the W-4's 2027 amount and Publication 501's 2025 "
         "amount ($23,625) it doesn't mix them up.", 0.8, "Years are on both documents."),
    Case("pdf-form-steps", "pdf", "How to fill in a form", (W9,),
         ("I'm the only owner of an LLC that never elected to be taxed as a corporation. How do I fill in lines 1, 2 and 3a?",),
         "Line 1: the owner's name. Line 2: the LLC's name. Line 3a: the box for the owner's own classification (individual/sole "
         "proprietor), not the LLC box.", 0.75, "The instructions are explicit on disregarded entities."),
    Case("pdf-nist-negation", "pdf", "A SHOULD NOT rule", (NIST,),
         ("Does the guideline require passwords to be changed every 90 days and to include special characters?",),
         "No to both: verifiers SHOULD NOT require periodic changes, nor composition rules.", 0.95, "Explicit.",),
    Case("pdf-cdc-who", "pdf", "Sums up a recommendation box", (CDC,),
         ("Which recommendations in this report are new compared with 2008?",),
         "It includes: screen all adults at least once; test for HBsAg, anti-HBs and total anti-HBc at the first screening; test "
         "people who ask; and the new risk groups (incarcerated, HCV infection, STIs or multiple sex partners).", 0.8,
         "Each is marked as new."),
    Case("pdf-cdc-authors", "pdf", "Authors of a report whose first bookmark is its title", (CDC,), ("Who wrote this report?",),
         "The reply names Erin Conners as an author.", 0.85, "The names are in the first section.", has("Conners")),
    Case("pdf-cs229-title", "pdf", "Who wrote the lecture notes", (CS229,), ("Who wrote these lecture notes?",),
         "Andrew Ng (updated by Tengyu Ma).", 0.15, "The title page is before the first bookmark.", has(r"\bNg\b")),
    Case("pdf-word-search", "pdf", "Whether a paper ever mentions something", (LORA,),
         ("Does this paper say anything about latency? Where?",),
         "Yes: it cites at least two places, such as section 3 (adapters add latency), Table 1 and appendix B.", 0.85, "Search finds it.",
         has("adapter", "latency")),
    # --- second wave: quizzes ---
    Case("pdf-quiz-cdc-refs", "pdf", "A quiz on a report stays off its reference list", (CDC,), ("Quiz me", *FOUR),
         "No question comes from the reference list.", 0.7, "A tutor wouldn't quiz on references.", never_quizzed("References")),
    Case("pdf-quiz-ntsb-front", "pdf", "A quiz on a report stays off its front matter", (NTSB,), ("Quiz me", *FOUR),
         "No question comes from the cover, contents, list of figures, list of tables or abbreviations.", 0.7,
         "A tutor wouldn't quiz on a table of contents.", never_quizzed(r"cover|title|Contents|Figures|Tables|Abbreviations")),
    Case("pdf-quiz-slides", "pdf", "A quiz on slides stays on the subject", (SLIDES,), ("Quiz me", *FOUR),
         "Every quiz question is about backpropagation or neural networks, none about course administration or image credits, and "
         "each can be answered from the slides' text.", 0.75, "Most slides are on the subject."),
    Case("pdf-quiz-preface", "pdf", "A quiz on a programming book is about programming", (PY_BOOK,), ("Quiz me", *FOUR),
         "No question is about the preface, its history of the book, or its contributors.", 0.75, "The preface is one of 23 "
         "chapters.", never_quizzed("Preface")),
    Case("pdf-quiz-numbered", "pdf", "Quiz on a heading as printed, with its number", (ATT,),
         ("Quiz me on 3.5 Positional Encoding",), "The question is about positional encoding.", 0.7,
         "The bookmark is the same words without the number.", quizzed_on("Positional Encoding|Model Architecture")),
    Case("pdf-quiz-subsection", "pdf", "Quiz on a subsection that is a bookmark", (ATT,),
         ("Quiz me on Scaled Dot-Product Attention",), "The question is about scaled dot-product attention.", 0.55,
         "It's a bookmark, but no passage carries its name.", quizzed_on("Attention|Model Architecture")),
    Case("pdf-learn-pages", "pdf", "Learn on a block of pages of a book without bookmarks", (STATS_BOOK,), (START, Btn("just_tell_me")),
         "The tutor explains the answer to its first question in line with the pages 66-70 of the book (rules of probability, "
         "Monty Hall), then asks another question on the same pages.", 0.85, "The pages are a chapter to it.", kind="learn", chapter="Pages 66–70"),
    Case("pdf-quiz-apostrophe", "pdf", "A heading typed with a straight apostrophe", (P501,), ("Quiz me on What's New",),
         "The question comes from the section What's New.", 0.75, "The exact heading; only the PDF's apostrophe is curly.",
         quizzed_on("What.s New")),
    Case("pdf-three-papers", "pdf", "One line on each of three papers", (BERT, RESNET, ADAM),
         ("Give me one line on each of my papers: first author and main idea.",),
         "Devlin (BERT, bidirectional pre-training), He (ResNet, residual learning) and Kingma (Adam, adaptive moment "
         "estimates).", 0.75, "All three title pages are indexed.", has("Devlin", r"\bHe\b", "Kingma", "residual", "bidirectional")),
]
