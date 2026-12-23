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
    line = f'PT {start:%m/%d/%Y} - {end:%m/%d/%Y}'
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


def written(line: str, count: int = 6, unit: str = 'weeks', quote: str | None = None) -> tuple[Facts, Event]:
    """A course with a length and no dates, quoted from the page that holds `line`."""
    return facts(course(length=weeks(count, quote or line, unit)), nerve='yes', degenerative='no'), event(line)


@pytest.mark.parametrize(('cpt', 'answers', 'limit'), [
    (SPINE, {'nerve': 'yes', 'degenerative': 'no'}, 6), (SPINE, {'nerve': 'no', 'degenerative': 'yes'}, 4),
    (KNEE, {'injury': 'no'}, 3)])
@pytest.mark.parametrize('extra', [-1, 0, 1])
def test_length_without_dates_can_only_be_too_short(cpt, answers, limit, extra):
    line = f'PT for {limit + extra} weeks'
    verdict = check('aetna', cpt, facts(course(length=weeks(limit + extra, line)), **answers), event(line))
    assert verdict.outcome == 'NEEDS REVIEW'
    reasons = ' '.join(verdict.reasons)
    assert f'{limit + extra} weeks of treatment ({(limit + extra) * 7} days, p2)' in reasons
    assert f'asks for {limit} weeks' in reasons
    if extra < 0:
        assert (verdict.status, verdict.questions) == ('not met', [])
    else:
        assert (verdict.status, verdict.questions) == ('unknown', ['When did the therapy start and end?'])
        assert 'no dates' in reasons


@pytest.mark.parametrize(('count', 'unit', 'text', 'found'), [
    (3, 'months', 'PT for three months', '12 weeks of treatment (84 days, p2)'),
    (50, 'days', 'PT for 50 days', '50 days (7 weeks) of treatment (p2)'),
    *((6, 'weeks', text, '6 weeks of treatment (42 days, p2)') for text in (
        'completed 6 weeks of physical therapy', 'a 6-week course of therapy', 'PT x6 weeks', 'PT for six (6) weeks',
        'PT for 6+ weeks', 'PT 6 wks', 'a 6-wk course', '6 full weeks of PT', '6 consecutive weeks of PT'))])
def test_length_as_written(count, unit, text, found):
    given, fax = written(text, count, unit)
    assert unsupported(given, fax.pages) == []
    assert found in ' '.join(check('aetna', SPINE, given, fax).reasons)


@pytest.mark.parametrize('line', [
    'PT started 12/1, 6 weeks', 'PT since 12/01/2026, 6 weeks', 'Refer to PT x 6 weeks', 'Referral: PT x 6 weeks',
    'Patient to attend PT x 6 weeks', 'Trial of PT x 6 weeks', 'Rec PT x 6 weeks', 'Discussed PT for 6 weeks',
    'PT, RTC 6 weeks', 'PT maximum 6 weeks', 'Failed ibuprofen. Refer to PT x 6 weeks', 'Continue PT for 6 weeks',
    'PT for another 6 weeks', 'PT for the next 6 weeks', 'PT ordered, 6 weeks', 'PT, follow up in 6 weeks',
    'PLAN: PT 2x/week for 6 weeks', 'PT 6 weeks recommended', 'therapy 6 weeks ago', 'less than 6 weeks of PT',
    'did not complete 6 weeks of PT', 'has not had 6 weeks of PT', 'no PT for 6 weeks', 'pain for 6 weeks',
    'lumbar radiculopathy x 6 weeks', 'pain for 6 weeks despite ibuprofen', 'PT started after 6 weeks of symptoms',
    'Ibuprofen for 6 weeks without relief'])
def test_length_without_dates_is_never_met(line):
    given, fax = written(line)
    verdict = check('aetna', SPINE, given, fax)
    assert (verdict.status, verdict.questions) == ('unknown', ['When did the therapy start and end?'])


@pytest.mark.parametrize(('count', 'line', 'quote'), [
    (8, 'PT for 6 weeks', None), (6, 'PT for 16 weeks', None), (6, 'PT for 6 months', None),
    (4, 'PT for 4 more weeks', None), (2, 'PT 1-2 weeks', None), (2, 'PT 1 - 2 weeks', None),
    (2, 'PT between one and two weeks', None), (2, 'PT up to  2 weeks', None), (2, 'PT, 1 out of 2 weeks', None),
    (2, '1 of the 2 weeks of PT', None), (2, 'week 1 of a 2-week program', None),
    (2, 'PT 1-2 weeks', '2 weeks'), (2, 'PT 1 to 2 weeks', '2 weeks'), (2, 'up to 2 weeks of PT', '2 weeks of PT'),
    (2, '1 of 2 weeks of PT', '2 weeks of PT'), (2, 'PT for 1.2 weeks', '2 weeks')])
def test_part_of_another_length_is_not_a_length(count, line, quote):
    given, fax = written(line, count, quote=quote)
    [problem] = unsupported(given, fax.pages)
    assert f'{count} weeks' in problem
    assert check('aetna', SPINE, given, fax).status == 'unknown'


@pytest.mark.parametrize(('line', 'start', 'end'), [
    ('PT started 12/1, 8 weeks', (date(2026, 12, 1), '12/1'), None),
    ('PT 10/01/2026 to 10/14, 8 weeks', (date(2026, 10, 1), '10/01/2026'), (date(2026, 10, 14), '10/14')),
    ('PT until January, 8 weeks', None, (date(2027, 1, 15), 'until January')),
    ('PT 12/22/2026, 8 weeks', (date(2026, 12, 22), '12/22/2026'), None)])
def test_an_unusable_date_makes_the_length_unknown(line, start, end):
    treated = course(start=day(*start) if start else None, end=day(*end) if end else None,
                     length=weeks(8, 'PT … 8 weeks'))
    verdict = check('aetna', SPINE, facts(treated, nerve='yes'), event(line))
    assert (verdict.status, verdict.outcome) == ('unknown', 'NEEDS REVIEW')


def test_an_unusable_length_makes_the_dates_unknown():
    treated, line = lasting(60)
    treated = treated.model_copy(update={'length': weeks(9, '9 weeks')})
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line)).status == 'unknown'


def test_course_ending_after_arrival_is_unknown():
    line = 'PT 10/01/2026 - 12/22/2026, 12 weeks'
    treated = course(start=day(date(2026, 10, 1), line), end=day(date(2026, 12, 22), line), length=weeks(12, line))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line)).status == 'unknown'


def test_course_ending_before_it_starts_is_unknown():
    line = 'PT 10/01/2026 - 09/01/2026'
    treated = course(start=day(date(2026, 10, 1), line), end=day(date(2026, 9, 1), line))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line)).status == 'unknown'


def test_planned_weeks_after_arrival_do_not_count():
    line = 'PT since 12/01/2026, 8 weeks'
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
    '12/3/26', '12/03/2026', '12/3/2026', '2026-12-03', 'December 3, 2026', 'Dec 3, 2026', 'December 3rd, 2026',
    '12-03-2026', '12-3-26', '12.3.2026', '3 Dec 2026', '12 / 03 / 2026', '10/01/2026-12/03/2026'])
def test_date_in_its_quote(text):
    given = facts(course(end=day(date(2026, 12, 3), text)))
    assert unsupported(given, event(text).pages) == []


@pytest.mark.parametrize('text', [
    'Sept 8, 2026', 'September 8th, 2026', '09-08-2026', '9-8-26', '9.8.2026', '8 Sep 2026'])
def test_september_as_written(text):
    line = f'PT {text} - 11/17/2026'
    treated = course(start=day(date(2026, 9, 8), line), end=day(date(2026, 11, 17), line))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line)).status == 'met'


@pytest.mark.parametrize('text', ['since last month', '12/30/2026', '2/3/2026', '12/03/2025', '3 December',
                                  '13 Dec 2026', '12/3/202'])
def test_date_must_be_in_its_quote(text):
    given = facts(course(end=day(date(2026, 12, 3), text)))
    [problem] = unsupported(given, event(text).pages)
    assert '2026-12-03' in problem and text in problem


@pytest.mark.parametrize(('line', 'status'), [
    ('PT 2x/week since 09/08/2026', 'met'), ('Dates of care: 09/08/2026 - 11/17/2026', 'met'),
    ('PHYSICAL THERAPY\n09/08/2026 - 11/17/2026', 'met'), ('ibuprofen since 09/08/2026 for back pain', 'met'),
    ('PT start date: 09/08/2026', 'met'), ('PT initial eval 09/08/2026, discharged 10/20/2026', 'met'),
    ('back pain 09/08/2026 - 11/17/2026', 'unknown'),
    ('back pain since 09/08/2026', 'unknown'), ('PT note. Back pain since 09/08/2026', 'unknown'),
    ('back pain since 09/08/2026, sent to PT', 'unknown'), ('Visit: 09/08/2026', 'unknown'),
    ('PT for low back pain since 09/08/2026', 'unknown'), ('PT ordered 09/08/2026', 'unknown'),
    ('PT referral 09/08/2026', 'unknown'), ('Refer to PT 09/08/2026', 'unknown'),
    ('Discussed PT 09/08/2026', 'unknown'), ('PT recommended 09/08/2026', 'unknown'),
    ('no PT since 09/08/2026', 'unknown'), ('PLAN: PT 09/08/2026', 'unknown'),
    ('PT until 09/08/2026', 'unknown')])
def test_start_date_must_be_about_treatment(line, status):
    treated = course(start=day(date(2026, 9, 8), '09/08/2026'), end=day(date(2026, 11, 17), 'Visit: 11/17/2026', 3))
    given, fax = facts(treated, nerve='yes'), event(line, 'Visit: 11/17/2026')
    assert check('aetna', SPINE, given, fax).status == status
    assert len(unsupported(given, fax.pages)) == (status == 'unknown')


@pytest.mark.parametrize('line', [
    'Dates of service: 09/08/2026 - 10/20/2026',
    'Physical Therapy Discharge Summary\nDates of service: 09/08/2026 - 10/20/2026',
    'PT 09/08/2026 - 10/20/2026, will continue home exercise program',
    'Completed PT 09/08/2026 to 10/20/2026 without relief of pain',
    'Completed 6 weeks of formal PT for low back pain 09/08/2026 - 10/20/2026',
    'PT 09/08/2026-10/20/2026', 'PT Sept 8, 2026 - Oct 20, 2026', 'Dates of care: 09/08/2026 - 10/20/2026: 9 visits',
    'PT 09/08/2026 -- 10/20/2026', 'PT 09/08/2026 up to 10/20/2026'])
def test_a_range_ends_the_course_on_its_own_end(line):
    start, own_end = day(date(2026, 9, 8), line), day(date(2026, 10, 20), line)
    visit = day(date(2026, 11, 17), 'Visit: 11/17/2026', 3)
    fax = event(line, 'Visit: 11/17/2026')
    assert check('aetna', SPINE, facts(course(start=start, end=own_end), nerve='yes'), fax).status == 'met'
    stretched = facts(course(start=start, end=visit), nerve='yes')
    assert check('aetna', SPINE, stretched, fax).status == 'unknown'
    [problem] = unsupported(stretched, fax.pages)
    assert "the range's own end" in problem


@pytest.mark.parametrize('line', ['PT 09/08/2026 - 09/20/2026', 'PT 09/08/2026 to 09/20',
                                  'PT 09/08/2026 until Sept 20'])
def test_a_visit_date_does_not_stretch_a_short_range(line):
    treated = course(start=day(date(2026, 9, 8), '09/08/2026'), end=day(date(2026, 11, 17), 'Visit: 11/17/2026', 3))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line, 'Visit: 11/17/2026')).status == 'unknown'


def test_a_full_range_needs_its_end():
    line = 'PT 09/08/2026 - 10/20/2026'
    [problem] = unsupported(facts(course(start=day(date(2026, 9, 8), line))), event(line).pages)
    assert "the range's own end" in problem


def test_a_start_date_alone_asks_only_for_the_end():
    line = 'PT since 09/08/2026'
    given = facts(course(start=day(date(2026, 9, 8), line)), nerve='yes', degenerative='no')
    verdict = check('aetna', SPINE, given, event(line))
    assert (verdict.status, verdict.questions) == ('unknown', ['When did the therapy end?'])
    assert 'gives the start of the therapy (p2) but no end date' in ' '.join(verdict.reasons)


@pytest.mark.parametrize(('line', 'start', 'count'), [
    ('Start of care: 09/08/2026. Plan: PT 2x/week for 6 weeks', '09/08/2026', 6),
    ('PT start date: 09/08/2026. Plan of care: 2x/week x 6 weeks', '09/08/2026', 6),
    ('PT initial evaluation 09/08/2026. Frequency/Duration: 2x/week for 6 weeks', '09/08/2026', 6),
    ('PT started 09/08/2026. Continue PT for 6 weeks', '09/08/2026', 6),
    ('PT 2x/week x 6 weeks starting 09/08/2026', '09/08/2026', 6), ('Trial of PT 09/08/2026 x 6 weeks', '09/08/2026', 6),
    ('PT 09/01/2026 to 09/20, 8 weeks', '09/01/2026', 8), ('PT 09/01/2026 - Sept 20, 8 weeks', '09/01/2026', 8),
    ('PT 09/01/2026, discharged 09/20, 8 weeks', '09/01/2026', 8),
    ('PT 09/01/2026 - present, 8 weeks', '09/01/2026', 8), ('PT since 09/01/2026, 8 weeks', '09/01/2026', 8)])
def test_a_length_without_an_end_date_is_never_met(line, start, count):
    treated = course(start=day(date(2026, 9, int(start[3:5])), start), length=weeks(count, f'{count} weeks'))
    given, fax = facts(treated, nerve='yes', degenerative='no'), event(line, 'Status 11/17/2026')
    verdict = check('aetna', SPINE, given, fax)
    assert unsupported(given, fax.pages) == []
    assert (verdict.status, verdict.questions) == ('unknown', ['When did the therapy end?'])
    assert 'no end date' in ' '.join(verdict.reasons)


@pytest.mark.parametrize('line', ['PT 09/01/2026 - present, 8 weeks', 'PT since 09/01/2026, 8 weeks'])
def test_the_date_of_the_note_can_end_a_course(line):
    treated = course(start=day(START, line), end=day(date(2026, 11, 17), 'Status 11/17/2026', 3), length=weeks(8, line))
    assert check('aetna', SPINE, facts(treated, nerve='yes'), event(line, 'Status 11/17/2026')).status == 'met'


def test_a_length_without_a_start_date_is_never_met():
    line = 'PT for 8 weeks, ended 11/17/2026'
    treated = course(end=day(date(2026, 11, 17), line), length=weeks(8, line))
    verdict = check('aetna', SPINE, facts(treated, nerve='yes', degenerative='no'), event(line))
    assert (verdict.status, verdict.questions) == ('unknown', ['When did the therapy start?'])
    assert 'no start date' in ' '.join(verdict.reasons)


def test_dates_not_in_their_quotes_do_not_count():
    treated = course(start=day(START, 'PT since summer'), end=day(date(2026, 11, 1), 'PT since summer'))
    verdict = check('aetna', SPINE, facts(treated, nerve='yes'), event('PT since summer'))
    assert (verdict.status, verdict.outcome) == ('unknown', 'NEEDS REVIEW')


@pytest.mark.parametrize('change', [
    {'same_area': fact('yes', 'left shoulder')}, {'same_area': Fact(answer='yes')},
    {'result_quote': Quote(page=1, text='no better')}, {'result_quote': None}])
def test_area_and_result_need_a_good_quote(change):
    treated, line = lasting(60)
    given = facts(treated.model_copy(update=change), nerve='yes')
    assert check('aetna', SPINE, given, event(line)).status == 'unknown'


def test_one_course_must_have_both_the_length_and_the_failure():
    improved, line = lasting(60, result='improved')
    failed, _ = lasting(14)
    failed_line = f'PT {START:%m/%d/%Y} - 09/14/2026'
    failed = failed.model_copy(update={'start': day(START, failed_line, 3),
                                       'end': day(date(2026, 9, 14), failed_line, 3)})
    verdict = check('aetna', SPINE, facts(improved, failed, nerve='yes'), event(line, failed_line))
    assert verdict.status == 'not met'


@pytest.mark.parametrize(('cpt', 'number', 'reviewed'), [(SPINE, '0236', '2026-04-09'), (KNEE, '0171', '2026-03-31')])
def test_names_the_policy_and_its_review_date(cpt, number, reviewed):
    verdict = verdict_for(60, cpt, nerve='yes', injury='no')
    assert verdict.policy.startswith('https://www.aetna.com/') and verdict.policy.endswith(f'/{number}.html')
    assert verdict.reviewed == reviewed


# --- a person decides ---

def test_warning_sign_wins():
    treated, line = lasting(60)
    sign = WarningSign(kind='cord or cauda equina', quote=Quote(page=3, text='saddle numbness'))
    for courses in ([treated], []):
        verdict = check('aetna', SPINE, facts(*courses, nerve='yes', signs=[sign]), event(line, 'saddle numbness'))
        assert (verdict.status, verdict.outcome) == ('unknown', 'NEEDS REVIEW')
        assert 'cauda equina (p3: "saddle numbness")' in verdict.reasons[0] and verdict.questions == []


def test_warning_sign_with_a_bad_quote_still_wins():
    treated, line = lasting(60)
    given = facts(treated, nerve='yes', signs=[WarningSign(kind='tumor', quote=Quote(page=1, text='mass'))])
    verdict = check('aetna', SPINE, given, event(line))
    assert verdict.status == 'unknown'
    assert 'tumor' in verdict.reasons[0] and 'not found' in verdict.reasons[0] and 'p1' not in verdict.reasons[0]
    assert len(unsupported(given, event(line).pages)) == 1


@pytest.mark.parametrize('courses', [[], [course()]])
def test_no_treatment_is_missing_documents(courses):
    verdict = check('aetna', SPINE, facts(*courses, nerve='yes'), event())
    assert (verdict.status, verdict.outcome) == ('unknown', 'MISSING DOCUMENTS')
    assert 'records no treatment' in ' '.join(verdict.reasons)
    assert 'therapy notes' in ' '.join(verdict.questions)


def test_no_treatment_but_no_note_would_help():
    verdict = check('aetna', SPINE, facts(nerve='no', degenerative='no'), event())
    assert (verdict.status, verdict.outcome, verdict.questions) == ('not met', 'NEEDS REVIEW', [])
    assert 'records no treatment' in ' '.join(verdict.reasons)


def test_injured_knee_without_treatment_asks_for_both():
    verdict = check('aetna', KNEE, facts(injury='yes'), event())
    assert (verdict.status, verdict.outcome) == ('unknown', 'MISSING DOCUMENTS')
    assert 'records no treatment' in ' '.join(verdict.reasons)
    assert ['therapy notes' in q or 'X-rays' in q for q in verdict.questions] == [True, True]


def test_injured_knee_goes_to_a_person():
    verdict = verdict_for(60, KNEE, injury='yes')
    assert (verdict.status, verdict.outcome) == ('unknown', 'NEEDS REVIEW')
    assert len(verdict.questions) == 1 and 'X-rays' in verdict.questions[0]


@pytest.mark.parametrize('plan', [
    'Aetna Medicare Advantage', 'AETNA BETTER HEALTH MEDICAID', 'Aetna Medi-\ncare Advantage', 'Aetna Medi\n| care'])
def test_medicare_or_medicaid_anywhere(plan):
    treated, line = lasting(60)
    verdict = check('aetna', SPINE, facts(treated, nerve='yes'), event(line, plan))
    assert (verdict.status, verdict.outcome, verdict.policy) == ('unknown', 'NEEDS REVIEW', None)
    assert 'no criteria for this plan' in verdict.reasons[0]


def test_medicare_on_the_first_page_only():
    treated, line = lasting(60)
    fax = event(line)
    first = fax.pages[0].model_copy(update={'text': 'Aetna Medicare'})
    given = facts(treated, nerve='yes')
    assert check('aetna', SPINE, given, fax.model_copy(update={'pages': [first, fax.pages[1]]})).policy is None


def test_ordinary_words_are_not_medicare():
    treated, line = lasting(60)
    fax = event(line, 'medical care, immediate care, medication aid, media campaign')
    assert check('aetna', SPINE, facts(treated, nerve='yes'), fax).status == 'met'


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


def dated(fax_page: int, first: date, last: date, count: int, **fields) -> Course:
    line = f'Dates of care: {first:%m/%d/%Y} - {last:%m/%d/%Y} ({count} weeks'
    return Course(kind='therapy', start=day(first, line, fax_page), end=day(last, line, fax_page),
                  length=weeks(count, line, page=fax_page), result='not improved',
                  result_quote=Quote(page=fax_page, text='No improvement with conservative treatment'), **fields)


@needs_tesseract
def test_fax_2158_asks_about_the_diagnosis():
    fax = load_event(EVENTS / 'fax-2026-12-21-2158.pdf')
    therapy = dated(3, date(2026, 11, 11), date(2026, 12, 15), 5, same_area=quoted('yes', 3, 'lumbar stabilization'))
    given = Facts(injury=quoted('no', 2, 'No injury'), nerve_finding=quoted('yes', 2, 'Left ankle reflex reduced'),
                  degenerative=Fact(), courses=[therapy])
    assert unsupported(given, fax.pages) == []
    verdict = check('aetna', SPINE, given, fax)
    assert (verdict.status, verdict.questions) == ('unknown', [DEGENERATIVE_QUESTION])
    assert '5 weeks of treatment (35 days, p3); Aetna 0236 asks for 6 weeks' in verdict.reasons[0]


@needs_tesseract
def test_fax_2132_is_met():
    fax = load_event(EVENTS / 'fax-2026-12-21-2132.pdf')
    therapy = dated(3, date(2026, 11, 16), date(2026, 12, 14), 4, same_area=quoted('yes', 3, 'left knee quadriceps'))
    given = Facts(injury=quoted('no', 2, 'No injury'), nerve_finding=Fact(), degenerative=Fact(), courses=[therapy])
    assert unsupported(given, fax.pages) == []
    assert check('aetna', KNEE, given, fax).outcome == 'READY'


@needs_tesseract
def test_fax_0812_asks_two_questions():
    fax = load_event(EVENTS / 'fax-2026-12-21-0812.pdf')
    line = 'PT 2x/week since 10/26/2026, 8 weeks'
    therapy = Course(kind='therapy', start=day(date(2026, 10, 26), line, 3),
                     end=day(date(2026, 12, 14), 'Status 12/14/2026', 3), length=weeks(8, line, page=3),
                     same_area=quoted('yes', 3, 'lumbar spine'), result='not improved',
                     result_quote=Quote(page=3, text='conservative therapy has not resolved symptoms'))
    given = Facts(injury=Fact(), nerve_finding=Fact(), degenerative=Fact(), courses=[therapy])
    assert unsupported(given, fax.pages) == []
    verdict = check('aetna', SPINE, given, fax)
    assert (verdict.status, verdict.questions) == ('unknown', [NERVE_QUESTION, DEGENERATIVE_QUESTION])


@needs_tesseract
@pytest.mark.parametrize(('fax', 'page', 'cpt', 'start', 'end'), [
    ('0812', 3, SPINE, date(2026, 10, 26), date(2026, 12, 14)),
    ('1528', 6, SPINE, date(2026, 9, 8), date(2026, 11, 17)),
    ('2106', 3, KNEE, date(2026, 10, 5), date(2026, 11, 16)), ('2119', 3, SPINE, date(2026, 12, 3), date(2026, 12, 16)),
    ('2132', 3, KNEE, date(2026, 11, 16), date(2026, 12, 14)),
    ('2145', 3, SPINE, date(2026, 11, 10), date(2026, 12, 15)),
    ('2158', 3, SPINE, date(2026, 11, 11), date(2026, 12, 15))])
def test_start_dates_of_the_real_faxes_count(fax, page, cpt, start, end):
    fax = load_event(EVENTS / f'fax-2026-12-21-{fax}.pdf')
    treated = Course(kind='therapy', start=day(start, f'{start:%m/%d/%Y}', page), same_area=Fact(),
                     end=day(end, f'{end:%m/%d/%Y}', page))
    given = Facts(injury=Fact(), nerve_finding=Fact(), degenerative=Fact(), courses=[treated])
    assert unsupported(given, fax.pages) == []
    assert 'how long' not in ' '.join(check('aetna', cpt, given, fax).reasons)
