"""Turn an agent's summary into what the viewer shows: the title's parts, and each quote as a link to its place on
the page it cites."""

import re
from itertools import groupby, pairwise

from agents.intake.models import TITLE_ENDING, Page, Word

# A page reference, or a quote in curly or straight marks. The model mixes them, so the last form takes any pair.
PAGE_OR_QUOTE = re.compile(r'\bp(?P<page>\d{1,4})\b|“(?P<curly>[^“”]+)”|["“](?P<straight>[^"“”]+)["”]')
SHORTENED = re.compile(r'…|\.{3,}')
CHECKBOX = re.compile(r'\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\](?=\s)')
MARKDOWN = re.compile(r'[\\`*_\[\]<>&~|!]')
# Every link, reference and image needs a '[', and an HTML tag a '<'.
LINK_START = re.compile(r'[\[<]')
BEFORE_LINK = re.compile(r'[\\!]$')  # would escape our link's '[', or make it an image

# Outside quotes. A sentence ends before a capital, so "p1. The EHR" does and "Dr. Reilly" does too, harmlessly.
SENTENCE_END = re.compile(r'[.!?]\s+(?=[A-Z])|[.!?]\s+$')
NEW_SENTENCE = re.compile(r'\s+[A-Z]')
FOLLOWING = re.compile(r'\s*(?:[—–-]|\(|on)\s*')  # between a quote and the page it cites

Box = list[float]


def _entity(match: re.Match) -> str:
    """As a character reference: unlike a backslash, nothing around it can turn it back into Markdown syntax."""
    return f'&#{ord(match[0])};'


def split_title(markdown: str) -> tuple[str | None, str | None, str]:
    """Title, action and the rest, from `# Referral: <title> — <OUTCOME>: <action>`."""
    lines = markdown.splitlines()
    at = next((i for i, line in enumerate(lines) if line.startswith('# ')), None)
    if at is None:
        return None, None, markdown
    line = lines[at].rstrip()
    ending = TITLE_ENDING.search(line)
    title = line[2:ending.start() if ending else None].strip().removeprefix('Referral:').strip()
    action = ending[0].partition(':')[2].strip() if ending else ''
    return title or None, action or None, '\n'.join(lines[:at] + lines[at + 1:]).strip('\n')


def _quoted_pages(line: str, matches: list[re.Match]) -> list[tuple[re.Match, int | None]]:
    """Each quote on the line with the page it cites, looking only within its sentence: the page right after it
    (`“x” — p2`), else the last one leading up to it (`p2: “x”`), else the first after it (`“x” and “y” — p2`)."""
    sentence, clause, places = 0, 0, []
    for i, match in enumerate(matches):
        gap = line[matches[i - 1].end() if i else 0:match.start()]
        if i and (SENTENCE_END.search(gap) or matches[i - 1][0][-2:-1] in ('.', '!', '?') and NEW_SENTENCE.match(gap)):
            sentence, clause = sentence + 1, clause + 1
        elif ';' in gap:
            clause += 1
        follows = bool(i and not matches[i - 1]['page'] and FOLLOWING.fullmatch(gap)
                       and line[match.end():match.end() + 1] != ':')
        places.append((sentence, clause, follows))

    def page_for(at: int) -> int | None:
        if at + 1 < len(matches) and matches[at + 1]['page'] and places[at + 1][2]:
            return int(matches[at + 1]['page'])
        for level in (1, 0):  # its clause, then its sentence
            near = [(i, int(m['page']), places[i][2]) for i, m in enumerate(matches)
                    if m['page'] and places[i][level] == places[at][level]]
            leading = [page for i, page, follows in near if i < at and not follows]
            after = [page for i, page, _ in near if i > at]
            earlier = [page for i, page, _ in near if i < at]
            if leading or after or earlier:
                return leading[-1] if leading else after[0] if after else earlier[-1]
        return None

    return [(m, page_for(i)) for i, m in enumerate(matches) if not m['page']]


def cite(markdown: str, pages: list[Page]) -> tuple[str, list[dict]]:
    """The Markdown with each quote on a line that names a page (`p1: "x"`) as the link `#cite-N`, and every citation.
    These are the only links left: the summary can repeat text from a fax, which must not pose as a citation."""
    by_number = {page.page: page for page in pages}
    citations = []

    def cite_line(line: str) -> str:
        checkbox = CHECKBOX.match(line)
        at = checkbox.end() if checkbox else 0
        matches = list(PAGE_OR_QUOTE.finditer(line, at))
        parts = [line[:at]]
        for match, page in _quoted_pages(line, matches):
            if page is not None:
                quote = match['curly'] or match['straight']
                found, boxes = find(quote, by_number[page]) if page in by_number else (False, [])
                before = BEFORE_LINK.sub(_entity, LINK_START.sub(_entity, line[at:match.start()]))
                parts += [before, f'[{MARKDOWN.sub(_entity, match[0])}](#cite-{len(citations)})']
                citations.append({'page': page, 'quote': quote, 'found': found, 'boxes': boxes})
                at = match.end()
        return ''.join([*parts, LINK_START.sub(_entity, line[at:])])

    return '\n'.join(map(cite_line, markdown.split('\n'))), citations


def _pattern(piece: str) -> re.Pattern:
    """The piece's letters and digits in order, as whole words ("AET93" is not a quote of "AET938368902"). Between two
    digits the marks must be the same: 1/12/2026 is not 11/2/2026."""
    characters = re.findall(r'([\W_]*)([^\W_])', piece)
    pattern = re.escape(characters[0][1])
    for (_, previous), (gap, character) in pairwise(characters):
        marks = [re.escape(c) for c in gap if not c.isspace()]
        exact = previous.isdigit() and character.isdigit()
        pattern += (r'\s*'.join(['', *marks, '']) or r'\s*' if exact else r'[\W_]*') + re.escape(character)
    return re.compile(rf'(?<![^\W_]){pattern}(?![^\W_])', re.IGNORECASE)


def _patterns(quote: str) -> list[re.Pattern]:
    return [_pattern(piece) for piece in SHORTENED.split(quote) if any(map(str.isalnum, piece))]


def places(quote: str, page: Page) -> list[tuple[str, int, int]]:
    """Where the quote is in each reading of the page that has it: the reading's text, start and end."""
    patterns = _patterns(quote)
    found = []
    for _, reading in groupby(page.words, key=lambda word: word.reading):
        text = ' '.join(word.text for word in reading)
        spans = _spans(patterns, text)
        if spans:
            found.append((text, spans[0][0], spans[-1][1]))
    return found


def find(quote: str, page: Page) -> tuple[bool, list[Box]]:
    """Whether the quote is on the page, and one box per line of it. OCR's spacing and stray marks don't matter, except
    marks between digits; a shortened quote (`a … b`) needs its pieces in order."""
    patterns = _patterns(quote)
    if not patterns:
        return False, []
    for _, reading in groupby(page.words, key=lambda word: word.reading):  # a match must not span two readings
        matched = _match(patterns, list(reading))
        if matched is not None:
            return True, _line_boxes(matched)
    return False, []


def _spans(patterns: list[re.Pattern], text: str) -> list[tuple[int, int]] | None:
    """Where each pattern matches, one after the other, or None if any is missing."""
    spans, at = [], 0
    for pattern in patterns:
        match = pattern.search(text, at)
        if not match:
            return None
        spans.append(match.span())
        at = match.end()
    return spans


def _match(patterns: list[re.Pattern], words: list[Word]) -> list[Word] | None:
    """The words the patterns cover, one after the other, or None if any is missing."""
    spans = _spans(patterns, ' '.join(word.text for word in words))
    if spans is None:
        return None
    matched, start = [], 0
    for word in words:
        end = start + len(word.text)
        # Skip marks with no letter or digit: a table rule read as "|" can be as tall as the page.
        if any(start < e and end > s for s, e in spans) and any(map(str.isalnum, word.text)):
            matched.append(word)
        start = end + 1
    return matched


def _same_line(a: Box, b: Box) -> bool:
    overlap = min(a[3], b[3]) - max(a[1], b[1])
    return b[0] >= a[0] and overlap >= min(a[3] - a[1], b[3] - b[1]) / 2


def _line_boxes(words: list[Word]) -> list[Box]:
    boxes: list[Box] = []
    for word in words:
        box = list(word.box)
        if boxes and _same_line(boxes[-1], box):
            last = boxes.pop()
            box = [last[0], min(last[1], box[1]), max(last[2], box[2]), max(last[3], box[3])]
        boxes.append(box)
    return boxes
