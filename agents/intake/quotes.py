"""Whether a quote from a fax supports a date or a length of treatment. When in doubt, it does not."""

import re
from datetime import date

from agents.intake.citations import places
from agents.intake.models import Page

NUMBERS = 'one two three four five six seven eight nine ten eleven twelve'.split()
UNITS = {'days': 'days?', 'weeks': 'w(?:ee)?ks?', 'months': 'mo(?:nth)?s?'}
# Before a length that is only part of one: "4-", "4 to", "up to", "2 of the", "week 2 of a".
PART = re.compile(rf'\b(?:up\s+to|(?:\d{{1,3}}|{"|".join(NUMBERS)})\b\)?(?:\s+[a-z]+)?\s*'
                  r'(?:[-–—/]|to|or|and|(?:out )?of(?: (?:a|an|the))?))\s*$', re.IGNORECASE)

# ponytail: word lists, not grammar. An order or a symptom in words they lack can pass as the start of a treatment; add
# the word when a real fax shows one.
TREATMENT = (r'\b(?:(?-i:P\.?T)|physio\w*|physical(?! exam)|therap(?:y|ies)|chiropract\w+|exercises?|medications?'
             r'|NSAIDs?|ibuprofen|naproxen|meloxicam|treatments?|treated|(?<!primary )(?<!urgent )care|conservative'
             r'|dates of service)\b')
SYMPTOM = (r'\b(?:pain|\w*aches?|LBP|discomfort|symptom\w*|radicul\w+|sciatica|numb\w*|tingling|weak\w*|swelling'
           r'|stiff\w*|locking|injur\w+|surgery)\b')
TOPIC = re.compile(rf'(?P<treatment>{TREATMENT})|{SYMPTOM}', re.IGNORECASE)
NOT_STARTED = re.compile(
    r'\b(?:plan\w*|refer\w*|order\w*|rec|recommend\w*|request\w*|schedul\w*|prescri\w*|authoriz\w*|approv\w*'
    r'|discuss\w*|offer\w*|advis\w*|will|to (?:start|begin|attend)|declined|refused|held|until|ended|discharged)\b'
    rf'|\b(?:no|not|never|without|off|stopped) (?:any )?{TREATMENT}', re.IGNORECASE)
# After a start date: " - 10/20/2026", "up to 10/20", "until Oct 20". `full` only if a year follows the numbers.
TO_DATE = re.compile(
    r'\s*(?:[-–—]+|(?:up to|to|through|thru|until)\b)\s*'
    r'(?P<end>\d{1,4}\s*[/.-]\s*\d{1,2}(?P<full>\s*[/.-]\s*\d{2})?'
    r'|(?:\d{1,2}\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d)', re.IGNORECASE)
SENTENCE_END = r'[.!?]\s+(?=[A-Z])|;'
HEADING = re.compile(r'(?:[^\s.:;]+\s+){0,3}[^\s.:;]*[^\W\d][^\s.:;]*:(?=\s)')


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


def starts_treatment(quote: str, page: Page, day: date, last: date | None) -> bool:
    """Whether the sentence with the date, in every reading of the page, is about a treatment that started. If a range
    starts there, it must end on `last`: a later visit must not stretch it."""
    found = [(text, _date(day).search(text, start, end)) for text, start, end in places(quote, page)]
    return bool(found) and all(match and _started(text[:match.start()], text[match.end():], last)
                               for text, match in found)


def _started(before: str, after: str, last: date | None) -> bool:
    before = re.split(SENTENCE_END, before)[-1]
    headings = list(HEADING.finditer(before))
    before = before[headings[-1].start():] if headings else before
    to = TO_DATE.match(after)  # before the split: "09/08/2026 - 09/20/2026: 3 visits"
    if to and (last or to['full']) and not (last and _date(last).match(after, to.start('end'))):
        return False
    after = re.split(rf'{SENTENCE_END}|\S+:\s', after, maxsplit=1)[0]
    after = after.partition(',')[0]  # "PT 09/08/2026, will continue at home" did start
    # The topic is the last one named before the date: "PT for back pain since" dates the pain. Else the first after it.
    # With a range, any treatment named before it will do: "PT for back pain 09/08/2026 - 10/20/2026".
    named = [bool(topic['treatment']) for topic in TOPIC.finditer(before)]
    named = named or [bool(topic['treatment']) for topic in TOPIC.finditer(after)][:1]
    return (any(named) if to else named[-1:] == [True]) and not NOT_STARTED.search(f'{before}#{after}')


def says_length(quote: str, page: Page, count: int, unit: str) -> bool:
    """Whether the quote has the whole length, not part of another one on the page, such as "4-6 weeks" or "2 of 6"."""
    number = rf'(?:{count}|{NUMBERS[count - 1]})' if 1 <= count <= len(NUMBERS) else str(count)
    length = re.compile(rf'(?:(?<![\w./–-])|(?<=\bx)){number}(?:\s*\({number}\))?\+?[\s-]*(?:(?:full|consecutive)\s+)?'
                        rf'{UNITS[unit]}\b', re.IGNORECASE)
    found = [(text, length.search(text, start, end)) for text, start, end in places(quote, page)]
    return bool(found) and all(match and not PART.search(text[:match.start()]) for text, match in found)
