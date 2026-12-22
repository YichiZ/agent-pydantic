"""Check the facts a model read in a fax against the insurer's published criteria. The model reads; code decides."""

import re
from datetime import date
from typing import Literal

from pydantic import BaseModel

from agents.intake.citations import find
from agents.intake.models import Event, Page

Status = Literal['met', 'not met', 'unknown']
Condition = tuple[Status, list[str], list[str]]  # status, reasons, questions


class Quote(BaseModel):
    page: int
    text: str


class Fact(BaseModel):
    answer: Literal['yes', 'no', 'unclear'] = 'unclear'
    quote: Quote | None = None


class Day(BaseModel):
    date: date
    quote: Quote


class Length(BaseModel):
    count: int
    unit: Literal['days', 'weeks', 'months']
    quote: Quote


class Course(BaseModel):
    kind: Literal['therapy', 'chiropractic', 'medication', 'home exercise', 'other']
    start: Day | None = None
    end: Day | None = None
    length: Length | None = None
    same_area: Fact
    result: Literal['not improved', 'improved', 'not assessed', 'unclear'] = 'unclear'
    result_quote: Quote | None = None


class WarningSign(BaseModel):
    kind: Literal['cord or cauda equina', 'infection', 'tumor', 'fracture', 'severe or worsening weakness']
    quote: Quote


class Facts(BaseModel):
    injury: Fact
    nerve_finding: Fact
    degenerative: Fact
    courses: list[Course] = []
    warning_signs: list[WarningSign] = []


class Verdict(BaseModel):
    status: Status
    outcome: Literal['READY', 'NEEDS REVIEW', 'MISSING DOCUMENTS']  # the best outcome this verdict allows
    reasons: list[str]
    questions: list[str]
    policy: str | None
    reviewed: str | None


# Meeting one way is enough. A way: a fact and the answer it needs, the weeks of treatment, and when those weeks apply.
POLICIES = {
    ('aetna', '72148'): {
        'name': 'Aetna 0236', 'link': 'https://www.aetna.com/cpb/medical/data/200_299/0236.html',
        'reviewed': '2026-04-09',
        'ways': [('nerve_finding', 'yes', 6, 'with a nerve finding on exam'),
                 ('degenerative', 'yes', 4, 'with a degenerative spine diagnosis')]},
    ('aetna', '73721'): {
        'name': 'Aetna 0171', 'link': 'https://www.aetna.com/cpb/medical/data/100_199/0171.html',
        'reviewed': '2026-03-31',
        'ways': [('injury', 'no', 3, 'for a knee that was not injured')]},
}
# What each answer means in words, and the question to ask when it is unclear.
WORDING = {
    'nerve_finding': {
        'yes': 'The exam shows a reflex or strength change in the leg',
        'no': 'The exam shows no reflex or strength change in the leg',
        'unclear': 'The fax does not clearly say whether the exam showed a reflex or strength change in the leg',
        'question': 'Did the exam show any reflex or strength change in the leg?'},
    'degenerative': {
        'yes': 'There is a degenerative spine diagnosis',
        'no': 'There is no degenerative spine diagnosis',
        'unclear': 'The fax does not clearly say whether there is a degenerative spine diagnosis',
        'question': 'Is there a degenerative spine diagnosis?'},
    'injury': {
        'yes': 'The knee was injured, so a person must check the X-rays',
        'no': 'The knee was not injured',
        'unclear': 'The fax does not clearly say whether the knee was injured',
        'question': 'Was the knee injured?'},
}
XRAY_QUESTION = 'Were X-rays of the knee taken, and what did they show?'
NO_TREATMENT: Condition = ('unknown', ['The fax records no treatment'],
                           ['What treatment was tried, from when to when, and did it help?'])
TREATMENT_NAMES = {'chiropractic': 'chiropractic care', 'other': 'treatment'}

OTHER_PLAN = re.compile('medicare|medicaid', re.IGNORECASE)
DAYS = {'days': 1, 'weeks': 7, 'months': 28}  # a month is at least 28 days
NUMBERS = 'one two three four five six seven eight nine ten eleven twelve'.split()


def has_criteria(payer_key: str | None, cpt: str | None) -> bool:
    return (payer_key, cpt) in POLICIES


# --- quotes ---

def _day_pattern(day: date) -> str:
    year = rf'(?:{day.year}|{day:%y})'
    return (rf'(?<![\d/])0?{day.month}/0?{day.day}/{year}(?!\d)|(?<!\d){day.isoformat()}(?!\d)'
            rf'|\b(?:{day:%B}|{day:%b}\.?) 0?{day.day},? {day.year}\b')


def _length_pattern(length: Length) -> str:
    """Not the end of a range or a plan: "4 - 6 weeks", "up to 6 weeks" and "2 of 6 weeks" don't say 6 weeks."""
    # ponytail: no abbreviations ("6 wks") and no numbers above twelve in words; those lengths count as unclear.
    word = f'|{NUMBERS[length.count - 1]}' if 1 <= length.count <= len(NUMBERS) else ''
    return rf'(?<![\w./–-])(?<!\bto )(?<!\d [–-] )(?<!\d o[fr] )(?:{length.count}{word})[\s-]*{length.unit[:-1]}s?\b'


def _supported(facts: Facts, pages: list[Page]) -> tuple[Facts, list[str]]:
    """The facts with every unsupported one turned to unclear, and what is wrong with each of those. A warning sign
    stays even if its quote is wrong: a person must look at it."""
    by_number = {page.page: page for page in pages}
    problems = []

    def holds(name: str, quote: Quote | None, value: object = '', pattern: str = '') -> bool:
        if quote is None:
            problem = 'needs a quote'
        elif quote.page not in by_number or not find(quote.text, by_number[quote.page])[0]:
            problem = f'"{quote.text}" is not on p{quote.page}'
        elif not re.search(pattern, quote.text, re.IGNORECASE):
            problem = f'{value} is not in its quote "{quote.text}"'
        else:
            return True
        problems.append(f'{name}: {problem}')
        return False

    def fact(name: str, given: Fact) -> Fact:
        nothing_said = given.answer == 'unclear' and given.quote is None
        return given if nothing_said or holds(name, given.quote) else Fact()

    def day(name: str, given: Day | None) -> Day | None:
        return given if given and holds(name, given.quote, given.date, _day_pattern(given.date)) else None

    def course(number: int, given: Course) -> Course:
        name = f'course {number} ({given.kind})'
        length = given.length
        nothing_said = given.result == 'unclear' and given.result_quote is None
        result_holds = nothing_said or holds(f'{name} result', given.result_quote)
        return given.model_copy(update={
            'start': day(f'{name} start', given.start),
            'end': day(f'{name} end', given.end),
            'length': length if length and holds(f'{name} length', length.quote, f'{length.count} {length.unit}',
                                                 _length_pattern(length)) else None,
            'same_area': fact(f'{name} same_area', given.same_area),
            'result': given.result if result_holds else 'unclear',
            'result_quote': given.result_quote if result_holds else None})

    for sign in facts.warning_signs:
        holds(f'warning sign ({sign.kind})', sign.quote)
    cleaned = facts.model_copy(update={
        **{name: fact(name, getattr(facts, name)) for name in WORDING},
        'courses': [course(n, given) for n, given in enumerate(facts.courses, start=1)]})
    return cleaned, problems


def unsupported(facts: Facts, pages: list[Page]) -> list[str]:
    """What is wrong with each quote that is missing, not on its page, or without the date or length it is for."""
    return _supported(facts, pages)[1]


# --- conditions ---

def _all(conditions: list[Condition]) -> Condition:
    """Every condition must hold: the worst status, and why."""
    statuses = {status for status, _, _ in conditions}
    worst = next(status for status in ('not met', 'unknown', 'met') if status in statuses)
    same = [condition for condition in conditions if condition[0] == worst]
    return worst, [r for _, reasons, _ in same for r in reasons], [q for _, _, asked in same for q in asked]


def _any(conditions: list[Condition]) -> Condition:
    """One is enough: the first that is met, else every reason, and the questions that could still change it."""
    met = next((condition for condition in conditions if condition[0] == 'met'), None)
    if met:
        return met
    status = 'unknown' if any(status == 'unknown' for status, _, _ in conditions) else 'not met'
    return status, [r for _, reasons, _ in conditions for r in reasons], [q for _, _, asked in conditions for q in asked]


def _cited(quote: Quote | None) -> str:
    return f' (p{quote.page}: "{quote.text}")' if quote else ''


def _fact(name: str, needed: str, fact: Fact) -> Condition:
    wording = WORDING[name]
    reasons = [wording[fact.answer] + _cited(fact.quote)]
    if fact.answer == 'unclear':
        return 'unknown', reasons, [wording['question']]
    return 'met' if fact.answer == needed else 'not met', reasons, []


def _days(course: Course, received: date) -> int | None:
    """Days of treatment up to the day the fax arrived, both ends included; the shorter if the fax gives both dates
    and a length. None if it gives neither, or if the dates can't be right."""
    start = course.start.date if course.start else None
    last = course.end.date if course.end else received
    if last > received or start and start > last:
        return None
    counts = [course.length.count * DAYS[course.length.unit]] if course.length else []
    if start and (course.end or course.length):
        counts.append((last - start).days + 1)
    return min(counts, default=None)


def _length(course: Course, treatment: str, days: int | None, weeks: int, asks: str) -> Condition:
    if days is None:
        return ('unknown', [f'The fax does not clearly say how long the {treatment} lasted'],
                [f'When did the {treatment} start and end?'])
    page = f'p{(course.end or course.length or course.start).quote.page}'
    whole, rest = divmod(days, 7)
    count = f'{whole} week{"" if whole == 1 else "s"}'
    found = f'{days} days ({count}) of treatment ({page})' if rest else f'{count} of treatment ({days} days, {page})'
    return 'met' if days >= weeks * 7 else 'not met', [f'{found}; {asks}'], []


def _course(course: Course, received: date, weeks: int, asks: str) -> Condition:
    treatment = TREATMENT_NAMES.get(course.kind, course.kind)
    area = {'yes': ('met', [], []),
            'no': ('not met', [f'The {treatment} was for another body part or side{_cited(course.same_area.quote)}'], []),
            'unclear': ('unknown', [f'The fax does not clearly say which body part or side the {treatment} was for'],
                        [f'Was the {treatment} for the same body part and side as the exam?'])}
    where = _cited(course.result_quote)
    ask_result = [f'Did the patient complete the {treatment}, and did it help?']
    result = {'not improved': ('met', [f'The {treatment} did not help{where}'], []),
              'improved': ('not met', [f'The {treatment} helped{where}'], []),
              'not assessed': ('unknown', [f'The result of the {treatment} was not assessed{where}'], ask_result),
              'unclear': ('unknown', [f'The fax does not clearly say whether the {treatment} helped{where}'], ask_result)}
    length = _length(course, treatment, _days(course, received), weeks, asks)
    return _all([area[course.same_area.answer], length, result[course.result]])


# --- the verdict ---

def check(payer_key: str, cpt: str, facts: Facts, event: Event) -> Verdict:
    """Whether the facts meet the insurer's criteria for the exam, with the reasons and what to ask the provider."""
    policy = POLICIES.get((payer_key, cpt))
    if any(OTHER_PLAN.search(page.text) for page in event.pages):
        policy = None
    signs = [f'Warning sign on p{sign.quote.page}: {sign.kind}. A person must review it first.'
             for sign in facts.warning_signs]
    if policy is None or signs:
        no_policy = [] if policy else ['There are no criteria for this plan and exam; a person must check it.']
        return _verdict('unknown', 'NEEDS REVIEW', signs + no_policy, [], policy)

    facts, _ = _supported(facts, event.pages)
    received = event.received_at.date()
    status, reasons, questions = _any([_way(way, policy['name'], facts, received) for way in policy['ways']])
    if any(name == 'injury' for name, *_ in policy['ways']) and facts.injury.answer != 'no':
        # An injured knee can qualify in ways that a person must judge.
        _, why, ask = _fact('injury', 'no', facts.injury)
        status, reasons, questions = 'unknown', reasons + why, questions + (ask or [XRAY_QUESTION])
    if status == 'not met':
        reasons = [*reasons, f'{policy["name"]} is not met by the ways we check']
    recorded = any(_days(course, received) is not None for course in facts.courses)
    outcome = 'READY' if status == 'met' else 'NEEDS REVIEW' if recorded else 'MISSING DOCUMENTS'
    return _verdict(status, outcome, [f'{reason}.' for reason in reasons], questions, policy)


def _way(way: tuple[str, str, int, str], policy_name: str, facts: Facts, received: date) -> Condition:
    name, needed, weeks, when = way
    asks = f'{policy_name} asks for {weeks} weeks {when}'
    courses = [_course(course, received, weeks, asks) for course in facts.courses]
    return _all([_fact(name, needed, getattr(facts, name)), _any(courses or [NO_TREATMENT])])


def _verdict(status: Status, outcome: str, reasons: list[str], questions: list[str], policy: dict | None) -> Verdict:
    return Verdict(status=status, outcome=outcome, reasons=list(dict.fromkeys(reasons)),
                   questions=list(dict.fromkeys(questions)), policy=policy and policy['link'],
                   reviewed=policy and policy['reviewed'])
