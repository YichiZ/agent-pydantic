import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from agents.intake.criteria import (
    Course,
    Day,
    Fact,
    Facts,
    Length,
    Quote,
    WarningSign,
    check,
    has_criteria,
    unsupported,
)
from agents.intake.models import Event, Page, Sender
from agents.intake.pdf import load_event
from agents.intake.tests.test_citations import words

EVENTS = Path(__file__).parents[1] / 'events'
SPINE, KNEE = '72148', '73721'
START = date(2026, 9, 1)
needs_tesseract = pytest.mark.skipif(not shutil.which('tesseract'), reason='needs tesseract')


def event(*lines: str) -> Event:
    """Page 1 holds the words that facts quote; `lines` are pages 2 and on. Received on 12/21/2026."""
    texts = ['present absent this area other area failed improved', *lines]
    return Event(event_id='e', source='fax', received_at='2026-12-21T09:00:00-05:00', sender=Sender(), recipient='r',
                 pages=[Page(page=n, text=text, words=words(text, 0.1)) for n, text in enumerate(texts, start=1)])


def fact(answer: str, text: str | None = None, page: int = 1) -> Fact:
    text = text or {'yes': 'present', 'no': 'absent'}.get(answer)
    return Fact(answer=answer, quote=Quote(page=page, text=text) if text else None)


def facts(*courses: Course, injury='unclear', nerve='unclear', degenerative='unclear', signs=()) -> Facts:
    return Facts(injury=fact(injury), nerve_finding=fact(nerve), degenerative=fact(degenerative),
                 courses=list(courses), warning_signs=list(signs))


def day(when: date, text: str, page: int = 2) -> Day:
    return Day(date=when, quote=Quote(page=page, text=text))


def weeks(count: int, text: str, unit='weeks', page: int = 2) -> Length:
    return Length(count=count, unit=unit, quote=Quote(page=page, text=text))


RESULT_QUOTES = {'not improved': 'failed', 'improved': 'improved'}


def course(result='not improved', same_area='yes', kind='therapy', **times) -> Course:
    quote = RESULT_QUOTES.get(result)
    return Course(kind=kind, same_area=fact(same_area), result=result,
                  result_quote=Quote(page=1, text=quote) if quote else None, **times)


def lasting(days: int, start: date = START, **fields) -> tuple[Course, str]:
    """A course of that many days, and the line that states its dates."""
    end = start + timedelta(days=days - 1)
    line = f'{start:%m/%d/%Y} - {end:%m/%d/%Y}'
    return course(start=day(start, line), end=day(end, line), **fields), line


def verdict_for(days: int, cpt: str = SPINE, result='not improved', same_area='yes', **answers):
    treated, line = lasting(days, result=result, same_area=same_area)
    return check('aetna', cpt, facts(treated, **answers), event(line))


# --- how long, and with what result ---

@pytest.mark.parametrize(('days', 'status'), [(41, 'not met'), (42, 'met')])
def test_spine_nerve_limit(days, status):
    assert verdict_for(days, nerve='yes', degenerative='no').status == status


@pytest.mark.parametrize(('days', 'status'), [(27, 'not met'), (28, 'met')])
def test_spine_degenerative_limit(days, status):
    assert verdict_for(days, degenerative='yes').status == status


@pytest.mark.parametrize(('days', 'status'), [(20, 'not met'), (21, 'met')])
def test_knee_limit(days, status):
    assert verdict_for(days, KNEE, injury='no').status == status


@pytest.mark.parametrize(('result', 'status', 'outcome'), [
    ('not improved', 'met', 'READY'), ('improved', 'not met', 'NEEDS REVIEW'),
    ('not assessed', 'unknown', 'NEEDS REVIEW'), ('unclear', 'unknown', 'NEEDS REVIEW')])
def test_result_decides(result, status, outcome):
    verdict = verdict_for(60, nerve='yes', result=result)
    assert (verdict.status, verdict.outcome) == (status, outcome)


def test_one_good_course_is_enough():
    good, line = lasting(71)
    other, other_line = lasting(50, result='improved')
    other = other.model_copy(update={'start': day(START, other_line, 3), 'end': day(other.end.date, other_line, 3)})
    for courses in ((good, other), (other, good)):
        assert check('aetna', SPINE, facts(*courses, nerve='yes'), event(line, other_line)).status == 'met'


def test_courses_are_not_added():
    treated, line = lasting(25)
    verdict = check('aetna', SPINE, facts(treated, treated, nerve='yes'), event(line))
    assert verdict.status == 'not met'


def test_shorter_of_dates_and_length():
    treated, line = lasting(35)
    line += ', 8 weeks'
    treated = treated.model_copy(update={'length': weeks(8, '8 weeks')})
    verdict = check('aetna', SPINE, facts(treated, nerve='yes', degenerative='no'), event(line))
    assert verdict.status == 'not met'
    assert '5 weeks of treatment (35 days, p2); Aetna 0236 asks for 6 weeks' in verdict.reasons[0]


@pytest.mark.parametrize(('count', 'unit', 'text', 'found'), [
    (3, 'months', 'three months', '12 weeks of treatment (84 days, p2)'),
    (6, 'weeks', '6 weeks', '6 weeks of treatment (42 days, p2)'),
    (6, 'weeks', 'a 6-week course', '6 weeks of treatment (42 days, p2)'),
    (50, 'days', '50 days', '50 days (7 weeks) of treatment (p2)')])
def test_length_as_written(count, unit, text, found):
    treated = course(length=weeks(count, text, unit))
    verdict = check('aetna', SPINE, facts(treated, nerve='yes'), event(text))
    assert verdict.status == 'met'
    assert found in ' '.join(verdict.reasons)


@pytest.mark.parametrize(('count', 'text'), [
    (8, '6 weeks'), (6, '16 weeks'), (6, '4-6 weeks'), (6, '4 to 6 weeks'), (6, '4 - 6 weeks'),
    (6, '2 of 6 weeks'), (4, '4 more weeks'), (6, '6 months')])
def test_length_must_be_in_its_quote(count, text):
    given = facts(course(length=weeks(count, text)), nerve='yes')
    assert len(unsupported(given, event(text).pages)) == 1
    assert check('aetna', SPINE, given, event(text)).status == 'unknown'


def test_course_ending_after_arrival_is_unknown():
    line = '10/01/2026 - 12/22/2026, 12 weeks'
    treated = course(start=day(date(2026, 10, 1), line), end=day(date(2026, 12, 22), line), length=weeks(12, line))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line)).status == 'unknown'


def test_course_ending_before_it_starts_is_unknown():
    line = '10/01/2026 - 09/01/2026'
    treated = course(start=day(date(2026, 10, 1), line), end=day(date(2026, 9, 1), line))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line)).status == 'unknown'


def test_planned_weeks_after_arrival_do_not_count():
    line = 'since 12/01/2026, 8 weeks'
    treated = course(start=day(date(2026, 12, 1), line), length=weeks(8, line))
    verdict = check('aetna', SPINE, facts(treated, nerve='yes'), event(line))
    assert verdict.status == 'not met' and '3 weeks of treatment (21 days' in verdict.reasons[0]


@pytest.mark.parametrize(('same_area', 'status'), [('no', 'not met'), ('unclear', 'unknown')])
def test_other_side_does_not_count(same_area, status):
    assert verdict_for(60, nerve='yes', same_area=same_area).status == status


# --- quotes ---

def test_unsupported_quote_is_unclear():
    treated, line = lasting(60)
    given = facts(treated).model_copy(update={'nerve_finding': fact('yes', 'ankle reflex reduced')})
    assert check('aetna', SPINE, given, event(line)).status == 'unknown'
    [problem] = unsupported(given, event(line).pages)
    assert 'ankle reflex reduced' in problem


def test_an_answer_needs_a_quote_and_an_existing_page():
    given = Facts(injury=Fact(answer='no'), nerve_finding=fact('yes', page=9), degenerative=Fact())
    assert len(unsupported(given, event().pages)) == 2


@pytest.mark.parametrize('text', [
    '12/3/26', '12/03/2026', '12/3/2026', '2026-12-03', 'December 3, 2026', 'Dec 3, 2026'])
def test_date_in_its_quote(text):
    given = facts(course(start=day(date(2026, 12, 3), text)))
    assert unsupported(given, event(text).pages) == []


@pytest.mark.parametrize('text', ['since last month', '12/30/2026', '2/3/2026', '12/03/2025', '3 December'])
def test_date_must_be_in_its_quote(text):
    given = facts(course(start=day(date(2026, 12, 3), text)))
    [problem] = unsupported(given, event(text).pages)
    assert '2026-12-03' in problem and text in problem


# --- a person decides ---

def test_warning_sign_wins():
    treated, line = lasting(60)
    sign = WarningSign(kind='cord or cauda equina', quote=Quote(page=3, text='saddle numbness'))
    for courses in ([treated], []):
        verdict = check('aetna', SPINE, facts(*courses, nerve='yes', signs=[sign]), event(line, 'saddle numbness'))
        assert (verdict.status, verdict.outcome) == ('unknown', 'NEEDS REVIEW')
        assert 'cauda equina' in verdict.reasons[0] and verdict.questions == []


def test_warning_sign_with_a_bad_quote_still_wins():
    treated, line = lasting(60)
    given = facts(treated, nerve='yes', signs=[WarningSign(kind='tumor', quote=Quote(page=1, text='mass'))])
    assert check('aetna', SPINE, given, event(line)).status == 'unknown'
    assert len(unsupported(given, event(line).pages)) == 1


@pytest.mark.parametrize('courses', [[], [course()]])
def test_no_treatment_is_missing_documents(courses):
    verdict = check('aetna', SPINE, facts(*courses, nerve='yes'), event())
    assert (verdict.status, verdict.outcome) == ('unknown', 'MISSING DOCUMENTS')
    assert verdict.questions


def test_injured_knee_goes_to_a_person():
    verdict = verdict_for(60, KNEE, injury='yes')
    assert (verdict.status, verdict.outcome) == ('unknown', 'NEEDS REVIEW')
    assert len(verdict.questions) == 1 and 'X-rays' in verdict.questions[0]


@pytest.mark.parametrize('plan', ['Aetna Medicare Advantage', 'AETNA BETTER HEALTH MEDICAID'])
def test_medicare_or_medicaid_anywhere(plan):
    treated, line = lasting(60)
    verdict = check('aetna', SPINE, facts(treated, nerve='yes'), event(line, plan))
    assert (verdict.status, verdict.outcome, verdict.policy) == ('unknown', 'NEEDS REVIEW', None)
    assert 'no criteria for this plan' in verdict.reasons[0]


NERVE_QUESTION = 'Did the exam show any reflex or strength change in the leg?'
DEGENERATIVE_QUESTION = 'Is there a degenerative spine diagnosis?'


def test_questions_only_when_an_answer_helps():
    assert verdict_for(50).questions == [NERVE_QUESTION, DEGENERATIVE_QUESTION]  # as in 0812
    assert verdict_for(14, nerve='yes', result='unclear').questions == []  # 2119
    knee = verdict_for(14, KNEE, result='unclear')  # 2027
    assert knee.status == 'unknown' and knee.questions == ['Was the knee injured?']
    assert '2 weeks of treatment (14 days, p2); Aetna 0171 asks for 3 weeks' in knee.reasons[0]


def test_short_treatment_is_named_even_when_another_way_is_open():
    verdict = verdict_for(35, nerve='yes')  # 2158
    assert (verdict.status, verdict.questions) == ('unknown', [DEGENERATIVE_QUESTION])
    assert '5 weeks of treatment (35 days, p2); Aetna 0236 asks for 6 weeks' in verdict.reasons[0]


def test_short_treatment_is_named_next_to_one_of_unknown_length():
    treated, line = lasting(14)
    verdict = check('aetna', SPINE, facts(treated, course(kind='medication'), nerve='yes'), event(line))
    assert verdict.status == 'unknown'
    assert '2 weeks of treatment (14 days, p2)' in verdict.reasons[0]
    assert 'When did the medication start and end?' in verdict.questions


def test_not_met_says_which_ways_were_checked():
    assert verdict_for(14, nerve='yes').reasons[-1].endswith('by the ways we check.')


def test_has_criteria():
    assert has_criteria('aetna', SPINE) and has_criteria('aetna', KNEE)
    for payer, cpt in [('aetna', '70551'), ('unitedhealthcare', SPINE), ('medicare', KNEE), (None, SPINE),
                       ('aetna', None)]:
        assert not has_criteria(payer, cpt)


# --- the real pages ---

def quoted(answer: str, page: int, text: str) -> Fact:
    return Fact(answer=answer, quote=Quote(page=page, text=text))


@needs_tesseract
def test_fax_1528_is_met():
    fax = load_event(EVENTS / 'fax-2026-12-21-1528.pdf')
    dates = 'Dates of care: 09/08/2026 - 11/17/2026 (10 weeks'
    therapy = Course(
        kind='therapy', start=day(date(2026, 9, 8), dates, 6), end=day(date(2026, 11, 17), dates, 6),
        length=weeks(10, dates, page=6), same_area=quoted('yes', 6, 'lumbar stabilization'), result='not improved',
        result_quote=Quote(page=6, text='completed without meaningful improvement; failed conservative management'))
    given = Facts(injury=Fact(), nerve_finding=quoted('yes', 3, 'R ankle 1+'), degenerative=Fact(), courses=[therapy])
    assert unsupported(given, fax.pages) == []
    verdict = check('aetna', SPINE, given, fax)
    assert (verdict.status, verdict.outcome, verdict.questions) == ('met', 'READY', [])
    assert '10 weeks of treatment (70 days, p6)' in ' '.join(verdict.reasons)  # the dates alone give 71


@needs_tesseract
def test_fax_2119_is_not_met():
    fax = load_event(EVENTS / 'fax-2026-12-21-2119.pdf')
    dates = '12/03/2026 - 12/16/2026 (2 weeks, 3 visits)'
    therapy = Course(
        kind='therapy', start=day(date(2026, 12, 3), dates, 3), end=day(date(2026, 12, 16), dates, 3),
        length=weeks(2, dates, page=3), same_area=quoted('yes', 3, 'lumbar stabilization'))
    given = Facts(injury=quoted('yes', 2, 'since lifting a couch'), degenerative=Fact(), courses=[therapy],
                  nerve_finding=quoted('yes', 2, 'Right ankle reflex reduced'))
    assert unsupported(given, fax.pages) == []
    verdict = check('aetna', SPINE, given, fax)
    assert (verdict.status, verdict.outcome, verdict.questions) == ('not met', 'NEEDS REVIEW', [])
    assert '2 weeks of treatment (14 days, p3); Aetna 0236 asks for 6 weeks' in verdict.reasons[0]
