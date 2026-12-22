"""Whether a quote from a fax supports a date or a length of treatment. When in doubt, it does not."""

import re
from datetime import date

from agents.intake.citations import places
from agents.intake.models import Page

NUMBERS = 'one two three four five six seven eight nine ten eleven twelve'.split()
UNITS = {'days': 'days?', 'weeks': 'w(?:ee)?ks?', 'months': 'mo(?:nth)?s?'}

# ponytail: word lists, not grammar. Wordings they miss count as unclear, or, for a plan or symptom they don't know,
# as treatment; add the word when a real fax shows one.
TREATMENT = re.compile(
    r'\b(?:(?-i:P\.?T)|physio\w*|physical(?! exam)|therap(?:y|ies)|chiropract\w+|(?:home )?exercises?|medications?'
    r'|NSAIDs?|ibuprofen|naproxen|meloxicam|treatments?|treated|(?<!primary )(?<!urgent )care|conservative)\b',
    re.IGNORECASE)
SYMPTOM = re.compile(
    r'\b(?:pain(?! relief)|\w*aches?|LBP|discomfort|symptom\w*|radicul\w+|sciatica|numb\w*|tingling|weak\w*|swelling'
    r'|stiff\w*|locking|injur\w+|surgery)\b', re.IGNORECASE)
# In the sentence, with "#" where the length or start date is.
NUMBER = rf'\b(?:\d+(?:st|nd|rd|th)?|{"|".join(NUMBERS)})\b\)?(?:\s+[a-z]+)?'
NOT_DONE = re.compile(
    r'\b(?:plan\w*|goals?|continue|continuing|another|additional|next|more(?! than)|orders?|ordered|follow|recommend\w*'
    r'|referred|prescri\w+|schedul\w+|request\w*|approv\w+|authoriz\w+|advised|await\w*|return|will|should|if|once'
    r'|until|needs?|requires?|begin|(?<!at )start|declined|refused|stopped|missed|up\s+to|less than|fewer than|at most'
    r'|nearly|almost|between|remaining|barely|half|short of|under|unable|never|proposed|offered|expected|starting|then'
    r'|would|could|can|held|off|frequency|eval\w*|rx|f/u'
    r'|not(?! (?:improv|help|resolv|respon|reliev|better|effective|work)))(?!\w)'
    rf'|\b(?:no|not|without|never) (?:any )?{TREATMENT.pattern}'
    r'|(?:\b(?:in|within|every|without)(?: the)?|<)\s*#|#\s*(?:ago|later|before|after|from|prior|apart)\b'
    rf'|{NUMBER}\s*(?:[-–—/]|to|or|and|(?:out )?of(?: (?:a|an|the|his|her))?)\s*#', re.IGNORECASE)
DONE = re.compile(r'\b(?:not improved|no improvement|failed|completed|despite)\b', re.IGNORECASE)
HEADING = re.compile(r'(?:[^\s.:;]+\s+){0,3}[^\s.:;]*[^\W\d][^\s.:;]*:(?=\s)')
SENTENCE_END = re.compile(r'[.!?]\s+(?=[A-Z])|;')


def on_page(quote: str, page: Page | None) -> bool:
    return bool(page and places(quote, page))


def _date(day: date) -> re.Pattern:
    year, gap = rf'(?:{day.year}|{day:%y})(?!\d)', r'\s*[/.-]\s*'
    month, number = rf'(?:{day:%B}|{day:%b}t?\.?)', rf'(?<!\d)0?{day.day}(?:st|nd|rd|th)?'
    return re.compile(
        rf'(?<![\d/.])0?{day.month}{gap}0?{day.day}{gap}{year}|(?<!\d){day.isoformat()}(?!\d)'
        rf'|\b{month}[\s-]+{number}(?:,\s*|\s+){day.year}\b|{number}[\s-]+{month},?[\s-]+{day.year}\b',
        re.IGNORECASE)


def says_date(quote: str, day: date) -> bool:
    return bool(_date(day).search(quote))


def starts_treatment(quote: str, page: Page, day: date) -> bool:
    """Whether the sentence with the date is about treatment that happened, not symptoms or an order."""
    return _about_treatment(quote, page, _date(day))


def says_length(quote: str, page: Page, count: int, unit: str, dated: bool) -> bool:
    """Whether the quote says that a treatment lasted this long: not a plan, a limit or how long symptoms lasted. The
    whole sentence on the page counts, so a short quote can't hide it. Between two dates (`dated`), a length needs no
    treatment word: it can only shorten the course."""
    if not dated and not TREATMENT.search(quote):
        return False
    number = rf'(?:{count}|{NUMBERS[count - 1]})' if 1 <= count <= len(NUMBERS) else str(count)
    length = re.compile(rf'(?:(?<![\w./–-])|(?<=\bx)){number}(?:\s*\({number}\))?\+?[\s-]*(?:(?:full|consecutive)\s+)?'
                        rf'{UNITS[unit]}\b', re.IGNORECASE)
    return _about_treatment(quote, page, length, dated)


def _about_treatment(quote: str, page: Page, value: re.Pattern, dated: bool = False) -> bool:
    """Whether the quote has the value, in a sentence about treatment in every reading of the page."""
    found = [(text, value.search(text, start, end)) for text, start, end in places(quote, page)]
    return bool(found) and all(match and _treated(text[:match.start()], text[match.end():], dated)
                               for text, match in found)


def _treated(before: str, after: str, dated: bool) -> bool:
    """Whether the sentence around a length or start date is about treatment that happened."""
    heading = max(HEADING.finditer(before), key=re.Match.end, default=None)
    at = max([heading.end() if heading else 0, *(m.end() for m in SENTENCE_END.finditer(before))])
    after = re.split(rf'{SENTENCE_END.pattern}|\S+:\s', after, maxsplit=1)[0]
    sentence = f'{before[at:]}#{after}'
    if NOT_DONE.search(sentence) or heading and NOT_DONE.search(heading[0]) and not DONE.search(sentence):
        return False
    if heading and at == heading.end():
        before = before[heading.start():]
    else:
        before = before[at:]
    after = after.partition(',')[0]  # "PT x 6 weeks, pain unchanged" is not 6 weeks of pain
    treatment, symptom = (_distance(words, before, after) for words in (TREATMENT, SYMPTOM))
    if symptom is not None:
        return treatment is not None and treatment < symptom
    return dated or treatment is not None


def _distance(words: re.Pattern, before: str, after: str) -> int | None:
    """How many words lie between the value and the nearest match."""
    gaps = [before[m.end():] for m in words.finditer(before)] + [after[:m.start()] for m in words.finditer(after)]
    return min((len(gap.split()) for gap in gaps), default=None)
