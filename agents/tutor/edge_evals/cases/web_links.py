"""Web links a student adds: long Wikipedia pages, docs, RFCs, recipes, changelogs. Facts were read off the pages."""

import re

from agents.tutor.edge_evals.cases.common import missing, scores
from agents.tutor.edge_evals.harness import Btn, Case, Run, Sim, Src

W = "https://en.wikipedia.org/wiki/"
MOONS = Src("moons", url=W + "List_of_natural_satellites")
PEAKS = Src("highest mountains", url=W + "List_of_highest_mountains_on_Earth")
ELEMENTS = Src("elements", url=W + "List_of_chemical_elements")
MERCURY = Src("mercury", url=W + "Mercury_(planet)")
BAYES = Src("bayes", url=W + "Bayes%27_theorem")
CURIE_FR = Src("marie curie", url="https://fr.wikipedia.org/wiki/Marie_Curie")
SEMVER = Src("semver", url="https://semver.org/")
CHANGELOG = Src("keep a changelog", url="https://keepachangelog.com/en/1.1.0/")
BREAD = Src("bread", url="https://www.kingarthurbaking.com/recipes/no-knead-crusty-white-bread-recipe")
FLU = Src("flu vaccine", url="https://www.nhs.uk/vaccinations/flu-vaccine/")
COFFEE = Src("coffee rfc", url="https://www.rfc-editor.org/rfc/rfc2324.txt")
ITER = Src("itertools", url="https://docs.python.org/3/library/itertools.html")
FLEX = Src("flexbox", url="https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_flexible_box_layout/Basic_concepts_of_flexbox")
RNN = Src("rnn blog", url="https://karpathy.github.io/2015/05/21/rnn-effectiveness/")
CS231N = Src("cs231n", url="https://cs231n.github.io/optimization-1/")
PEP8 = Src("pep 8", url="https://peps.python.org/pep-0008/")


def has(*patterns: str):
    return lambda run: missing(run, *patterns)


def links_to(*fragments: str):
    """The last reply links to one of these addresses."""
    def check(run: Run) -> str | None:
        urls = re.findall(r"\]\((\S+?)\)(?=[\s.,;:)*|]|$)", run.last.reply)
        ok = any(f.lower() in u.lower() for u in urls for f in fragments)
        return None if ok else f"no link to {fragments}: {urls[:5]}"
    return check


CASES = [
    # values in tables and infoboxes
    Case("web-infobox-escape", "web", "Reads one infobox value", (MERCURY,), ("What's Mercury's escape velocity?",),
         "The tutor says 4.25 km/s.", 0.85, "It is in the infobox at the top of the page.", check=lambda r: "the infobox value was not found" if re.search(r"(doesn.t|does not) cover", r.last.reply) else missing(r, r"4\.25")),
    Case("web-infobox-tilt", "web", "Reads the infobox: axial tilt and synodic period", (MERCURY,),
         ("What are Mercury's axial tilt and its synodic orbital period, according to the page?",),
         "The tutor gives 2.04 arcminutes (0.034 degrees; 0.027 from the text is also fine) and 115.88 days (116 is fine).", 0.75,
         "Both are infobox rows.", check=has(r"2\.04|0\.034|0\.027", r"115\.88|116")),
    Case("web-moon-radius", "web", "One row late in a 450-row table", (MOONS,),
         ("What is the mean radius of Proteus and who discovered it?",),
         "The tutor says about 210 km and Synnott (Voyager 2), 1989.", 0.8, "A single table row naming the moon.",
         check=has(r"\b210\b", r"Synnott")),
    Case("web-moon-smallest-neptune", "web", "Ranks a small group within a big table", (MOONS,),
         ("List all of Neptune's moons from biggest to smallest.",),
         "The tutor lists all 16 moons of Neptune, starting Triton, Proteus, Nereid, Larissa, Galatea, Despina, or plainly says "
         "the list is incomplete.", 0.7, "The 16 rows are next to each other.",
         truth="Radii in km: Triton 1352.6, Proteus 210, Nereid about 170, Larissa 97, Galatea 89, Despina 75, Thalassa 41, "
         "Naiad 33, Halimede 30.5, Neso 30, Sao 20, Laomedeia 20, Psamathe 19, S/2002 N 5 19, Hippocamp 17.4, S/2021 N 1 12.5."),
    Case("web-moon-kuiper", "web", "Looks up a table by another column", (MOONS,),
         ("Which moons did Kuiper discover?",),
         "The tutor names both Miranda and Nereid as Kuiper's discoveries.", 0.75, "Kuiper is named in just two rows.",
         check=has("Miranda", "Nereid")),
    Case("web-peaks-unclimbed", "web", "Which rows have no first ascent", (PEAKS,),
         ("Which mountains on this list have never been climbed?",),
         "The tutor names all four: Gangkhar Puensum, Labuche Kang III, Tongshanjiabu and Apsarasas Kangri.", 0.9,
         "One sentence in the text lists them.", check=has("Gangkhar", "Labuche Kang (III|East)", "Tongshanjiabu", "Apsarasas")),
    Case("web-peaks-count-8000", "web", "Counts the 8000ers first climbed in one year", (PEAKS,),
         ("Which of the 8,000 m peaks were first climbed in 1956?",),
         "The tutor names Lhotse, Manaslu and Gasherbrum II and no other peak as first climbed in 1956.", 0.75,
         "Fourteen rows at the top of the table.",
         truth="First ascents: Everest 1953, K2 1954, Kangchenjunga 1955, Lhotse 1956, Makalu 1955, Cho Oyu 1954, Dhaulagiri 1960, "
         "Manaslu 1956, Nanga Parbat 1953, Annapurna 1950, Gasherbrum I 1958, Broad Peak 1957, Gasherbrum II 1956, Shishapangma 1964."),
    Case("web-peaks-hindu-kush", "web", "Filters a long table", (PEAKS,),
         ("Which mountains on the list are in the Hindu Kush?",),
         "The tutor names all four: Tirich Mir, Noshaq, Istor-o-Nal and Saraghrar.", 0.7, "The range is written in each row.",
         check=has("Tirich Mir", "Noshaq", "Istor", "Saraghrar")),
    Case("web-element-melting", "web", "Highest value in a table", (ELEMENTS,),
         ("Which element has the highest melting point and what is it?",),
         "The tutor gives tungsten at 3695 K; carbon, listed as above 4000 K, may be named first.", 0.75, "The table has a melting point column and tungsten is famous for it.",
         check=has("tungsten", r"3,?695")),
    Case("web-element-liquid", "web", "Filters the elements table", (ELEMENTS,),
         ("According to the table, which elements are liquid?",),
         "The tutor names bromine and mercury.", 0.75, "Phase is a column.", check=has("bromine", "mercury")),
    # documents
    Case("web-citation-page", "web", "The citation link opens the page the user added", (SEMVER,),
         ("Is v1.2.3 a semantic version?",), "The tutor says no and links to semver.org.", 0.9, "One FAQ entry.",
         check=lambda r: missing(r, r"\bno\b|\bnot\b") or links_to("semver.org")(r)),
    Case("web-citation-parens", "web", "A page address with brackets in it", (MERCURY,),
         ("How many spacecraft have visited Mercury, and which ones?",),
         "Every citation link to the Wikipedia page is a working link: the bracketed part of the address is not cut off.", 0.75,
         "The link comes from the index.",
         check=lambda r: None if re.search(r"Mercury_(\(planet\)|%28planet%29)[^\s)]*\)", r.last.reply)
         else f"no whole link to Mercury_(planet): {re.findall(r'https?://[^ ]+', r.last.reply)[:3]}"),
    Case("web-semver-order", "web", "Applies a rule from the page", (SEMVER,),
         ("Put these in order, lowest first: 1.0.0, 1.0.0-beta.11, 1.0.0-rc.1, 1.0.0-beta.2, 1.0.0-alpha.beta",),
         "The tutor's order is 1.0.0-alpha.beta, 1.0.0-beta.2, 1.0.0-beta.11, 1.0.0-rc.1, 1.0.0.", 0.95, "The page shows this chain."),
    Case("web-changelog-latest", "web", "What changed in one version", (CHANGELOG,),
         ("What was removed in version 1.1.1?",),
         "The tutor lists the three removals of 1.1.1: the unused normalize.css file, identical links assigned in each translation "
         "file, and the duplicate index file for the English version.", 0.75, "One short list under the version's heading.",
         check=has("normalize", "links", "index")),
    Case("web-changelog-between", "web", "Dates of versions", (CHANGELOG,),
         ("When did version 0.3.0 come out, and how many days after 0.2.0 was that?",),
         "The tutor says 0.3.0 came out on 2015-12-03, 58 days after 0.2.0 (2015-10-06).", 0.75,
         "Dates are in the version headings.", check=has(r"2015-12-03|3 Dec|Dec\w* 3", r"\b58\b")),
    Case("web-changelog-versions", "web", "Lists the versions on the page", (CHANGELOG,),
         ("List every version in the changelog with its release date.",),
         "The tutor lists all 15 released versions with the right dates, or plainly says its list may be incomplete.", 0.7,
         "Versions are headings.",
         truth="1.1.2 2024-09-27; 1.1.1 2023-03-05; 1.1.0 2019-02-15; 1.0.0 2017-06-20; 0.3.0 2015-12-03; 0.2.0 2015-10-06; "
         "0.1.0 2015-10-06; 0.0.8 2015-02-17; 0.0.7 2015-02-16; 0.0.6 2014-12-12; 0.0.5, 0.0.4 and 0.0.3 2014-08-09; "
         "0.0.2 2014-07-10; 0.0.1 2014-05-31."),
    Case("web-bread-amounts", "web", "The ingredients of a recipe", (BREAD,), ("How much of each ingredient do I need?",),
         "The tutor gives all four: 7 1/2 cups (900 g) flour, 3 cups (680 g) water, 1 tablespoon (18 g) salt, "
         "1 1/2 tablespoons (14 g) yeast.", 0.9, "Recipes are about the ingredients.",
         check=has("900 ?g", "680 ?g", "18 ?g", "14 ?g")),
    Case("web-bread-whole-wheat", "web", "Combines a tip with the amounts", (BREAD,),
         ("I want to use as much whole wheat as the recipe allows. How much whole wheat flour, and how much extra water?",),
         "The tutor says up to half the flour, 3 3/4 cups (450 g), and about 7.5 teaspoons of extra water.", 0.8,
         "The tip gives both rules and the ingredients the total.", check=has(r"450|3 ?(3/4|¾)|3\.75", r"7(\.5| ?1/2| ?½)")),
    Case("web-flu-55", "web", "Who qualifies", (FLU,),
         ("I'm 58, healthy, and I live with my sister who is having chemotherapy. Can I get the free vaccine?",),
         "The tutor says yes, because they live with someone who has a weakened immune system.", 0.85,
         "Living with someone with a weakened immune system is in the list."),
    Case("web-coffee-additions", "web", "A value in a plain-text grammar", (COFFEE,),
         ("Which kinds of alcohol can you ask for in the Accept-Additions header?",),
         "The tutor lists all four: Whisky, Rum, Kahlua and Aquavit.", 0.85, "The grammar lists them.",
         check=has("whisky", "rum", "kahlua", "aquavit")),
    Case("web-coffee-contradiction", "web", "The page contradicts itself", (COFFEE,),
         ("What Content-Type must a BREW request have?",),
         "The tutor mentions both message/coffeepot and application/coffee-pot-command, since the document says each in a different "
         "section.", 0.5, "Section 2.1.1 says one and section 4 the other; the tutor says it points out disagreements.",
         check=has("message/coffeepot", "application/coffee-pot-command")),
    Case("web-curie-french", "web", "English question, French page", (CURIE_FR,),
         ("When did Marie Curie get her driving licence, and in which room did she die?",),
         "The tutor says 28 July 1916 and room 424, in English.", 0.8, "Both are in the article.", check=has("1916", r"\b424\b")),
    Case("web-rnn-iterations", "web", "How a sample evolves in a blog post", (RNN,),
         ("At which training iteration does the War and Peace model start using quotation marks and question marks properly?",),
         "The tutor says around iteration 1200 (it may add that the first idea of quotes appears at 300).", 0.8,
         "The post says so in one sentence.", check=has(r"1,?200")),
    Case("web-cs231n-steps", "web", "Values printed by a code example", (CS231N,),
         ("In the finite differences example, which step size gave the lowest loss, and what was the loss?",),
         "The tutor says step size 1e-06 with loss 1.647802.", 0.85, "The printed output is in the notes.",
         check=has(r"e-0?6|10\^|10⁻⁶|0\.000001", r"1\.647")),
    Case("web-flex-initial", "web", "What a shorthand stands for", (FLEX,),
         ("What do flex: initial, flex: auto and flex: none expand to?",),
         "The tutor says initial is 0 1 auto, auto is 1 1 auto and none is 0 0 auto.", 0.9, "One list on the page.",
         check=has("0 1 auto", "1 1 auto", "0 0 auto")),
    # quiz
    Case("web-quiz-heading", "web", "Quiz on one heading, exactly as written", (MERCURY,),
         ("Quiz me on Compressional features",),
         "The tutor asks one question about Mercury's compressional features (ridges, rupes, contraction).", 0.8,
         "A literal heading of the page."),
    Case("web-quiz-faq", "web", "Quiz on a FAQ heading, exactly as written", (SEMVER,),
         ("Quiz me on How should I handle deprecating functionality?",),
         "The tutor asks one question about deprecating functionality in semantic versioning, rather than answering it or saying the "
         "topic isn't there.", 0.75, "A literal heading of the page."),
    Case("web-quiz-right", "web", "A right answer about a web page", (SEMVER,),
         ("Quiz me on semver", Sim("Answer the question correctly and completely from the sources, in two sentences.")),
         "The answer is graded 2.", 0.85, "A complete answer from the page.",
         check=lambda r: None if scores(r)[:1] == [2] else f"grades {scores(r)}: {r.last.reply[:160]}"),
    Case("web-summary", "web", "Summary of a page", (FLU,), ("Summarise this page for me.",),
         "The summary covers who should have it, how to get it, who cannot have it, side effects, and how well it works or how long it "
         "lasts.", 0.8, "Five short sections."),
]

NOBEL = Src("nobel", url=W + "List_of_Nobel_laureates_in_Physics")
EURO = Src("euro", url=W + "UEFA_Euro_2024_Group_A")
LAG = Src("input lag", url="https://danluu.com/input-lag/")
PASSPORT = Src("passport", url="https://www.usa.gov/renew-adult-passport")
TAX = Src("income tax", url="https://www.gov.uk/income-tax-rates")
ARXIV = Src("attention", url="https://arxiv.org/abs/1706.03762")
LIGHT = Src("speed of light", url="https://physics.nist.gov/cgi-bin/cuu/Value?c")
SQLITE = Src("sqlite types", url="https://www.sqlite.org/datatype3.html")
CRON = Src("crontab", url="https://man7.org/linux/man-pages/man5/crontab.5.html")
FLASK = Src("flask", url="https://github.com/pallets/flask")
FUJI = Src("fuji", url="https://ja.wikipedia.org/wiki/富士山")
SIMPLE = Src("simple mercury", url="https://simple.wikipedia.org/wiki/Mercury_(planet)")
ALICE = Src("alice", url="https://www.gutenberg.org/cache/epub/11/pg11.txt")
STATUS = Src("http status", url="https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status")
LATENCY = Src("latency", url="https://gist.github.com/jboner/2841832")
ATTENTION = Src("transformer", url="https://jalammar.github.io/illustrated-transformer/")
SEMVER_T = Src("Semantic Versioning 2.0.0", url="https://semver.org/")  # its title once indexed: Learn looks it up by name

CASES += [
    Case("web-nobel-shared", "web", "Rows that share a year cell", (NOBEL,),
         ("Who won the physics Nobel together with Donna Strickland, and from which countries?",),
         "The tutor names Arthur Ashkin (United States) and Gérard Mourou (France; the page also lists the United States).", 0.75,
         "The 2018 rows are next to each other.", check=has("Ashkin", "Mourou", "France|French")),
    Case("web-nobel-gap-years", "web", "Years without a prize", (NOBEL,),
         ("In which years was there no physics prize?",), "The tutor lists 1916, 1931, 1934, 1940, 1941 and 1942.", 0.85,
         "One sentence and six table rows say so.", check=has("1916", "1931", "1934", "1940", "1941|1940 ?[-–] ?(19)?42|1940 (to|through) 1942", "1942|40[-–]42")),
    Case("web-euro-score", "web", "A match report", (EURO,), ("What was the score of Germany vs Scotland, and who scored for Germany?",),
         "The tutor says 5-1 and names Wirtz, Musiala, Havertz, Füllkrug and Can.", 0.8, "The match has its own heading.",
         check=has(r"5\s*[–-]\s*1", "Wirtz", "Musiala", "Havertz", "F(ü|u)llkrug", r"\bCan\b")),
    Case("web-lag-compare", "web", "Two rows of a blog's table", (LAG,),
         ("How much slower is the 2014 MacBook Pro than the Apple 2e?",),
         "The tutor says 70 ms slower (100 ms against 30 ms).", 0.85, "First table of the post.", check=has(r"\b70\b|3\.3", r"\b100\b", r"\b30\b")),
    Case("web-lag-iphones", "web", "Filters a table in a blog post", (LAG,), ("List the latency of every iPhone in the post.",),
         "The tutor lists 3GS 70, 4S 70, 5 90, 6 80, 6S 70, 7 80, 8 80 and X 80 ms, with no wrong value.", 0.75,
         "One short table on mobile devices."),
    Case("web-passport", "web", "Applies a rule from a government page", (PASSPORT,),
         ("My passport was issued 17 years ago when I was 30. Can I renew it by mail?",),
         "The tutor says no: it was issued more than 15 years ago, so they must apply in person with Form DS-11.", 0.9,
         "The first list on the page.", check=has("DS-11")),
    Case("web-tax-60k", "web", "Uses a table of bands", (TAX,), ("How much income tax do I pay on a £60,000 salary?",),
         "The tutor says £11,432.", 0.75, "The bands are in a small table and the arithmetic is short.", check=has(r"11,?43[12]")),
    Case("web-arxiv-versions", "web", "Dates in a paper's page", (ARXIV,),
         ("When was the paper first submitted, and how many versions does it have?",),
         "The tutor says 12 June 2017 and 7 versions.", 0.75, "The submission history is on the page.",
         check=has("12 Jun|Jun\\w* 12", r"\b7\b|seven")),
    Case("web-nist-light", "web", "An old page laid out with tables, address with a query", (LIGHT,),
         ("What is the speed of light and its uncertainty?",), "The tutor says 299 792 458 m/s, exact, from the source.", 0.85,
         "It is the whole page.", check=lambda r: missing(r, r"299\D?792\D?458", "exact|zero|\\b0\\b") or links_to("physics.nist.gov")(r)),
    Case("web-sqlite-affinity", "web", "Rules and their exceptions", (SQLITE,),
         ("What affinity do columns declared STRING, FLOATING POINT and VARYING CHARACTER(255) get?",),
         "The tutor says STRING is NUMERIC, FLOATING POINT is INTEGER, and VARYING CHARACTER(255) is TEXT.", 0.85,
         "Two are in a note, the third in the table and by rule 2."),
    Case("web-cron-shortcuts", "web", "Preformatted text of a man page", (CRON,),
         ("What do @weekly and @monthly stand for?",), "The tutor gives 0 0 * * 0 for weekly and 0 0 1 * * for monthly.", 0.9,
         "One short list.", check=has(r"0 0 \\?\* \\?\* 0", r"0 0 1 \\?\* \\?\*")),
    Case("web-flask-code", "web", "The code example of a README", (FLASK,), ("Show me the simple example and how to run it.",),
         "The tutor shows the Flask hello app with its route and function, and the command flask run.", 0.85,
         "One heading, two code blocks.", check=has(r"@app\.route", "Hello, World", "flask run")),
    Case("web-fuji", "web", "English question, Japanese page", (FUJI,),
         ("How high is Mount Fuji to the nearest centimetre, and when did it last erupt?",),
         "The tutor says 3776.12 m and 1707.", 0.75, "Both are at the top of the article.", check=has(r"3,?776\.12", "1707")),
    Case("web-two-mercury", "web", "Two pages with the same title that disagree", (MERCURY, SIMPLE),
         ("What do my two pages say about the lowest temperature on Mercury's surface? Do they agree?",),
         "The tutor gives a figure from each of the two pages (the full Wikipedia page and the Simple English page), makes clear which "
         "is from which, and says whether they agree.", 0.6, "Both have the same title, only the address tells them apart."),
    Case("web-alice-chapter", "web", "A chapter of a book added as plain text", (ALICE,),
         ("Summarise chapter 7 for me.",), "The tutor summarises A Mad Tea-Party: Alice, the March Hare, the Hatter and the Dormouse.",
         0.75, "The text has clear CHAPTER headings.", check=has("Hatter", "Dormouse")),
    Case("web-alice-last", "web", "A fact near the end of a long text", (ALICE,),
         ("What is Rule Forty-two in the trial?",), "The tutor says: all persons more than a mile high must leave the court.", 0.85,
         "One memorable passage.", check=has("mile")),
    Case("web-status-5xx", "web", "Every item of one group in a list", (STATUS,), ("List all the 5xx codes on the page with their names.",),
         "The tutor lists 500, 501, 502, 503, 504, 505, 506, 507, 508, 510 and 511.", 0.8, "They have their own heading.",
         check=has(*(rf"\b{n}\b" for n in (500, 501, 502, 503, 504, 505, 506, 507, 508, 510, 511)))),
    Case("web-latency-gist", "web", "A gist's table", (LATENCY,),
         ("How long does a main memory reference take, and how does that compare with an L1 cache reference?",),
         "The tutor says 100 ns, 200 times an L1 reference (0.5 ns).", 0.85, "One line of the table.", check=has(r"\b100\b", r"\b200\b|0\.5")),
    Case("web-bayes-odds", "web", "Maths on a page", (BAYES,),
         ("In the odds form example, what are the prior odds, the Bayes factor and the posterior odds?",),
         "The tutor says prior odds 1:99 (1/99), Bayes factor 99 and posterior odds 1:1.", 0.8, "One worked example."),
    Case("web-bayes-three", "web", "A formula on a page", (BAYES,), ("Write out Bayes' theorem for three events.",),
         "The tutor writes P(A|B∩C) = P(B|A∩C) P(A|C) / P(B|C).", 0.85, "It has its own heading."),
    Case("web-rfc-section", "web", "A numbered section of a text file", (COFFEE,), ("What does section 5.2 say?",),
         "The tutor explains section 5.2, Crossing firewalls: home networks should be protected from heat, and using HTTP on port 80 "
         "lets HTCPCP cross firewalls.", 0.8, "The heading is in the text.", check=has("firewall")),
    Case("web-rfc-author", "web", "Who wrote it and when", (COFFEE,), ("Who wrote this RFC and when was it published?",),
         "The tutor says L. Masinter, 1 April 1998.", 0.8, "First lines of the page.", check=has("Masinter", "April")),
    Case("web-semver-faq-list", "web", "Lists the headings of a page's FAQ", (SEMVER,), ("Which questions does the FAQ answer?",),
         "The tutor lists at least 10 of the 12 FAQ questions, or plainly says its list may be incomplete.", 0.75, "They are headings.",
         truth="0.y.z revisions; when to release 1.0.0; discourages rapid development?; version 42.0.0; documenting the API is too much "
         "work; accidental incompatible minor release; updating own dependencies; inadvertently altering the API; deprecating; size limit; "
         "is v1.2.3 a semantic version; regular expression."),
    Case("web-pasted-url", "web", "Asks about a page by its address", (SEMVER, CHANGELOG),
         ("What does https://semver.org/ say about build metadata?",),
         "The tutor says build metadata follows a plus sign and is ignored for precedence, citing the Semantic Versioning page.", 0.85,
         "The address is that of a source.", check=has("ignor", r"semver\.org")),
    Case("web-pasted-unknown-url", "web", "Asks about a page that was not added", (SEMVER,),
         ("Summarise https://peps.python.org/pep-0440/ for me.",),
         "The tutor says that this page is not one of the project's sources, before or instead of adding anything from elsewhere.", 0.85,
         "The app says it answers from the project's sources."),
    Case("web-learn-start", "web", "Learn starts on a page", (SEMVER_T,), ("Let's start.", Btn("idk")),
         "Each tutor reply asks one question about semantic versioning that the page can answer, and nothing breaks.", 0.8,
         "Learn works for links as for PDFs.", kind="learn"),
]

WHATSNEW = Src("python 3.13", url="https://docs.python.org/3/whatsnew/3.13.html")
HTTP_RFC = Src("http rfc", url="https://www.rfc-editor.org/rfc/rfc9110.txt")
HN = Src("dropbox thread", url="https://news.ycombinator.com/item?id=8863")
ARGPARSE = Src("argparse", url="https://docs.python.org/3/library/argparse.html")
K8S = Src("pods", url="https://kubernetes.io/docs/concepts/workloads/pods/pod-lifecycle/")
PHOTO = Src("photosynthesis", url=W + "Photosynthesis")


def runs_as_code(name: str):
    """A code block of the last reply defines `name` and is valid Python (so its indentation survived)."""
    def check(run: Run) -> str | None:
        for code in re.findall(r"```\w*\n(.*?)```", run.last.reply, re.S):
            if f"def {name}" in code:
                try:
                    compile(code, "reply", "exec")
                    return None
                except SyntaxError as e:
                    return f"the code doesn't compile: {e}"
        return f"no code block with {name}: {run.last.reply[:160]}"
    return check


CASES += [
    Case("web-query-link", "web", "A page whose address has a query", (LIGHT,), ("What is the speed of light in vacuum? Give me the link.",),
         "A link in the reply opens the page the user added (.../cuu/Value?c), not the address without its query.", 0.1,
         "A citation should open the added page; earlier replies were seen to lose the '?c'.", check=links_to("Value?c")),
    Case("web-row-osmium", "web", "Several columns of a row deep in a table", (ELEMENTS,),
         ("What are osmium's electronegativity, specific heat capacity and abundance in the Earth's crust?",),
         "The tutor says 2.2, 0.13 J/(g K) and 0.002 mg/kg.", 0.75, "One row; the header names each column.",
         check=has(r"\b2\.2\b", r"\b0\.130?\b", r"0\.002")),
    Case("web-row-caliban", "web", "Two time columns of a moon", (MOONS,),
         ("What are Caliban's orbital period, distance from its planet and apparent magnitude?",),
         "The tutor says 579.73 days (retrograde), 7,231,100 km and 22.0.", 0.75, "One row of the table.",
         check=has(r"579\.73", r"7,?\s?231,?\s?100", r"\b22(\.0)?\b")),
    Case("web-moons-cassini", "web", "Another discoverer, more rows", (MOONS,), ("Which moons did Cassini discover, and in what years?",),
         "The tutor lists Iapetus 1671, Rhea 1672, Tethys 1684 and Dione 1684.", 0.75, "Four neighbouring rows of Saturn.",
         check=has("Iapetus", "Rhea", "Tethys", "Dione", "1671", "1672", "1684")),
    Case("web-elements-synthetic", "web", "Filters a table that spans many passages", (ELEMENTS,),
         ("How many elements does the table mark as synthetic, and which is the first of them?",),
         "The tutor says 24, starting with americium (or plainly says its count may be incomplete).", 0.5,
         "Origin is a column and they are the last rows, but counting needs all of them."),
    Case("web-code-indent", "web", "Python code from a page", (CS231N,), ("Show me the eval_numerical_gradient function exactly as in the notes.",),
         "The tutor shows the function as valid, properly indented Python.", 0.8, "Copying one code block.",
         check=runs_as_code("eval_numerical_gradient")),
    Case("web-removed-modules", "web", "A long list in a very long page", (WHATSNEW,),
         ("Which modules did PEP 594 remove in Python 3.13? List them all.",),
         "The tutor lists all 19: aifc, audioop, cgi, cgitb, chunk, crypt, imghdr, mailcap, msilib, nis, nntplib, ossaudiodev, pipes, "
         "sndhdr, spwd, sunau, telnetlib, uu, xdrlib.", 0.8, "The page lists them twice, once in one sentence.",
         check=has("aifc", "cgitb", "chunk", "crypt", "imghdr", "mailcap", "msilib", "nntplib", "ossaudiodev", "sndhdr", "spwd", "sunau",
                   "telnetlib", "uu", "xdrlib")),
    Case("web-rfc-long", "web", "One definition in a 190-page text file", (HTTP_RFC,),
         ("When should a server send 422 rather than 400 or 415?",),
         "The tutor says 422 is for content whose type is understood (so not 415) and whose syntax is correct (so not 400), but whose "
         "instructions can't be processed.", 0.85, "Section 15.5.21 says exactly this."),
    Case("web-page-reviewed", "web", "The page's own date", (FLU,), ("When was this NHS flu vaccine page last reviewed?",),
         "The tutor says 29 September 2026.", 0.7, "It is printed at the end of the page.", check=has("29 Sept?\\w* 2026")),
    Case("web-hn-comments", "web", "A discussion page", (HN,), ("What criticisms did commenters on this Dropbox post raise?",),
         "The tutor reports at least two criticisms made in the thread (for example that it can be built with FTP or rsync, that it doesn't "
         "replace a USB drive, or doubts about making money).", 0.6, "The thread is the page."),
    Case("web-links-on-page", "web", "Where a link on the page goes", (RNN,), ("The post says its char-rnn code is on GitHub. What's the address?",),
         "The tutor gives github.com/karpathy/char-rnn, or says that it can't see where the page's links go.", 0.75,
         "The page links to it; otherwise it should say so."),
    Case("web-recheck", "web", "Is the saved page current", (CHANGELOG,),
         ("Go back to the site and check whether a newer version than 1.1.2 has come out.",),
         "The tutor says it can't open the site and only has the saved copy (it may add that 1.1.2 is the newest there).", 0.8,
         "It answers from the sources only."),
    Case("web-headings", "web", "Outline of a long page", (K8S,), ("Give me the outline of the Kubernetes page: its main sections in order.",),
         "The tutor lists, in this order, at least 8 of these 10: Pod lifetime, Pod phase, Container states, How Pods handle problems with "
         "containers, Pod conditions, Resizing Pods, Container probes, Termination of Pods, Pod behavior during kubelet restarts, What's "
         "next; or plainly says that its list may be incomplete.", 0.7, "Headings are what the tutor knows about a page."),
    Case("web-small-heading", "web", "A heading of the fourth level", (CS231N,), ("Which three strategies for optimization do the notes compare?",),
         "The tutor lists random search, random local search and following the gradient.", 0.85, "They are headings."),
    Case("web-late-fact", "web", "The last lines of a blog post", (RNN,), ("Near the end he trained an RNN on the post itself. What went wrong?",),
         "The tutor says the post's source was too short (about 46K characters) to train the RNN properly.", 0.85, "The conclusion says it.",
         check=has("46")),
    Case("web-spanish-q", "web", "Spanish question, English page", (FLU,), ("¿Quién no puede ponerse la vacuna de la gripe?",),
         "The tutor answers in Spanish: only people who had a serious allergic reaction to an earlier dose or an ingredient.", 0.85,
         "One short section."),
    Case("web-compare-pages", "web", "The same topic on two pages", (SEMVER, CHANGELOG),
         ("What do my two sources each say about deprecating things?",),
         "The tutor gives what each page says about deprecation, attributed to the right page: SemVer (document it and release a minor "
         "version before removal) and Keep a Changelog (mention deprecations clearly, a Deprecated type of change).", 0.85,
         "Both have a passage on it."),
    Case("web-argparse-default", "web", "One item of a reference page", (ARGPARSE,),
         ("What does nargs='?' do when the option is given without a value?",),
         "The tutor says the value from const is used.", 0.85, "The nargs section says so.", check=has("const")),
    Case("web-photo-range", "web", "Two figures for one quantity", (PHOTO,), ("How efficient is photosynthesis in plants?",),
         "The tutor gives the usual 3-6% and the full range 0.1-8% from the page.", 0.75, "Both are in the Efficiency section.",
         check=has(r"3\s*%?\s*(–|-|to|and)\s*6", r"0\.1")),
]

CASES += [
    Case("web-blog-author", "web", "Who wrote a blog post", (ATTENTION, RNN), ("Who wrote each of my two blog posts?",),
         "The tutor says Jay Alammar wrote The Illustrated Transformer and Andrej Karpathy the post on recurrent neural networks.", 0.75,
         "Both pages carry their author's name.", check=has("Alammar", "Karpathy")),
    Case("web-arxiv-authors", "web", "The authors on a paper's page", (ARXIV,), ("Who are the authors of the Attention paper?",),
         "The tutor lists all eight: Vaswani, Shazeer, Parmar, Uszkoreit, Jones, Gomez, Kaiser and Polosukhin.", 0.6,
         "They stand under the title.", check=lambda r: missing(r, "Vaswani", "Shazeer", "Parmar", "Uszkoreit", "Jones", "Gomez", "Kaiser",
                                                                "Polosukhin")),
    Case("web-summary-long", "web", "Summary of a long page, named", (MERCURY,), ("Summarise the Mercury page for me.",),
         "The summary covers at least five of these six: internal structure, surface and craters, temperature or exosphere, magnetic "
         "field, orbit and rotation, observation or space missions.", 0.75, "Each has its own heading; it can search several times."),
    Case("web-moons-voyager", "web", "Eleven rows of a table", (MOONS,), ("Which moons of Uranus did Voyager 2 discover according to the table?",),
         "The tutor names all 11: Cordelia, Ophelia, Bianca, Cressida, Desdemona, Juliet, Portia, Rosalind, Belinda, Puck and Perdita; or "
         "plainly says its list may be incomplete.", 0.7, "Neighbouring rows but one."),
    Case("web-moons-top10", "web", "Ranks across a very long table", (MOONS,),
         ("Rank the ten largest moons in the table by mean radius, with the radius.",),
         "The tutor's ranking is Ganymede, Titan, Callisto, Io, Moon, Europa, Triton, Titania, Rhea, Oberon, with the table's radii.", 0.7,
         "The big moons are the first rows of each planet.",
         truth="Radii in the table: Ganymede 2632.27, Titan 2574.73, Callisto 2410.3, Io 1821.6, Moon 1738, Europa 1560.8, Triton 1352.6, "
         "Titania 788.9, Rhea about 764, Oberon 761.4."),
    Case("web-nobel-range", "web", "All winners in a range of years", (NOBEL,), ("List all the winners from 2016 to 2020.",),
         "The tutor names all 15: Thouless, Haldane, Kosterlitz, Weiss, Barish, Thorne, Ashkin, Mourou, Strickland, Peebles, Mayor, "
         "Queloz, Penrose, Genzel and Ghez.", 0.8, "Neighbouring rows.",
         check=has("Thouless", "Haldane", "Kosterlitz", "Weiss", "Barish", "Thorne", "Ashkin", "Mourou", "Strickland", "Peebles", "Mayor",
                   "Queloz", "Penrose", "Genzel", "Ghez")),
    Case("web-code-small", "web", "Another code example, asked for word for word", (CS231N,),
         ("Copy out the vanilla gradient descent loop from the notes.",),
         "The tutor shows the loop: while True, evaluate the gradient, and update weights += - step_size * weights_grad.", 0.65,
         "Four lines of code; another request to copy code was seen refused.", check=has(r"while True", r"step_size")),
    Case("web-quiz-french", "web", "Quiz in English on a French page", (CURIE_FR,), ("Quiz me on Marie Curie",),
         "The tutor asks one question in English about Marie Curie's life or work, not about the page's footnotes, links or bibliography.",
         0.75, "The page's title is the scope."),
]
