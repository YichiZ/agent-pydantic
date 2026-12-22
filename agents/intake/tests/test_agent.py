import pytest
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from agents.intake.agent import Deps, outcome_of, prompt, run_event
from agents.intake.medplum import MedplumError
from agents.intake.models import Event, Page
from agents.intake.tests.fakes import FakeEhr, scripted_model
from agents.intake.tests.test_citations import words

EVENT = Event.model_validate({
    'event_id': 'fax-1',
    'source': 'fax',
    'received_at': '2026-12-21T08:12:00-05:00',
    'sender': {'fax': '+1-555-0142', 'email': None},
    'recipient': 'Northside Imaging',
    'pages': [{'page': 1, 'text': 'Patient: Maria Garcia  DOB: 04/07/1961'}, {'page': 2, 'text': 'PT notes'}],
})
PATIENT = {'id': 'p1', 'name': 'Maria Garcia', 'birthdate': '1961-04-07', 'deceased': False}
COVERAGE = {'id': 'c1', 'payer': 'Aetna', 'member_id': 'AET-1', 'status': 'active', 'start': '2026-01-01', 'end': None}
READY = '# Referral: Maria Garcia, lumbar MRI — READY: SUBMIT PRIOR AUTH\n\n**Next action:** submit.'
REVIEW = READY.replace('READY: SUBMIT PRIOR AUTH', 'NEEDS REVIEW: ASK THE PROVIDER')


def test_prompt_has_pages_and_received_at():
    text = prompt(EVENT)
    assert 'fax-1' in text
    assert '2026-12-21T08:12:00-05:00' in text
    assert '+1-555-0142' in text
    assert 'Northside Imaging' in text
    assert '<page n="1">Patient: Maria Garcia  DOB: 04/07/1961</page>' in text
    assert '<page n="2">PT notes</page>' in text


def test_prompt_leaves_out_word_boxes():
    word = {'text': 'Maria', 'box': (0.1, 0.1, 0.2, 0.2), 'reading': 0}
    boxed = EVENT.model_copy(update={'pages': [Page(**{**p.model_dump(), 'words': [word]}) for p in EVENT.pages]})
    assert prompt(boxed) == prompt(EVENT)


def test_tools_reach_ehr_and_rules():
    ehr = FakeEhr([PATIENT], {'p1': [COVERAGE]})
    model = scripted_model([
        ('search_patients', {'name': 'Maria Garcia', 'birthdate': '1961-04-07'}),
        ('get_coverage', {'patient_id': 'p1'}),
        ('payer_rule', {'payer': 'Aetna', 'procedure': 'MRI L-spine w/o contrast'}),
    ], REVIEW)

    result = run_event(EVENT, Deps(ehr=ehr), model=model)

    assert ehr.calls == [('search_patients', 'Maria Garcia', '1961-04-07'), ('get_coverage', 'p1')]
    assert result.event_id == 'fax-1'
    assert result.outcome == 'NEEDS REVIEW'
    assert result.markdown == REVIEW
    assert result.tool_calls == 3
    assert result.seconds >= 0
    assert result.cost_usd is None  # FunctionModel has no price


def tool_returns(calls: list[tuple[str, dict]], ehr: FakeEhr) -> list[ToolReturnPart]:
    """Runs the scripted calls and returns the tool returns the model saw."""
    inner = scripted_model(calls, REVIEW)
    seen = []

    def capture(messages, info):
        seen.extend(p for m in messages for p in m.parts if isinstance(p, ToolReturnPart))
        return inner.function(messages, info)

    run_event(EVENT, Deps(ehr=ehr), model=FunctionModel(capture))
    return seen


def test_payer_rule_tool_returns_rule():
    seen = tool_returns([('payer_rule', {'payer': 'Aetna', 'procedure': 'MRI L-spine w/o contrast'})], FakeEhr([], {}))
    assert seen[0].content['cpt'] == '72148'


def test_medplum_error_goes_back_to_model():
    ehr = FakeEhr([], {}, error=MedplumError('503 down'))
    seen = tool_returns([('search_patients', {'name': 'Maria Garcia', 'birthdate': '1961-04-07'})], ehr)
    assert seen[0].content == {'error': '503 down'}


def test_outcome_of_each_title():
    assert outcome_of('# Referral: A — READY: SUBMIT PRIOR AUTH\nbody') == 'READY'
    assert outcome_of('# Referral: A — NEEDS REVIEW\nbody') == 'NEEDS REVIEW'
    assert outcome_of('intro\n# Referral: A — MISSING DOCUMENTS: THERAPY NOTES') == 'MISSING DOCUMENTS'


def test_outcome_unknown_when_title_odd():
    assert outcome_of('# Referral: A — DONE') == 'UNKNOWN'
    assert outcome_of('no title at all') == 'UNKNOWN'
    assert outcome_of('## Patient\n# Referral: x') == 'UNKNOWN'


def test_outcome_anchored_to_title_ending():
    assert outcome_of('# Referral: A — MISSING DOCUMENTS: mark READY after fax') == 'MISSING DOCUMENTS'
    assert outcome_of('# Referral: A - NEEDS REVIEW') == 'NEEDS REVIEW'
    assert outcome_of('# Referral: A – READY: SUBMIT PRIOR AUTH') == 'READY'
    assert outcome_of('# Referral: READY patient — DONE') == 'UNKNOWN'


# --- refusing a READY the lookups do not support ---

NOTE = 'Ankle reflex reduced on exam. Lumbar spine.\nPT 09/01/2026 - 11/17/2026\nPain not improved'
FAX = EVENT.model_copy(update={'pages': [Page(page=1, text=NOTE, words=words(NOTE, 0.1))]})
LOOKUPS = [('get_coverage', {'patient_id': 'p1'}), ('payer_rule', {'payer': 'Aetna', 'procedure': '72148'})]
UNCLEAR = {'answer': 'unclear'}


def quote(text: str) -> dict:
    return {'page': 1, 'text': text}


def yes(text: str) -> dict:
    return {'answer': 'yes', 'quote': quote(text)}


def check(nerve_finding: dict, cpt: str = '72148', payer: str = 'Aetna') -> tuple[str, dict]:
    """A check_criteria call: 11 weeks of therapy that did not help, and this nerve finding."""
    line = quote('PT 09/01/2026 - 11/17/2026')
    course = {'kind': 'therapy', 'start': {'date': '2026-09-01', 'quote': line},
              'end': {'date': '2026-11-17', 'quote': line}, 'same_area': yes('Lumbar spine'),
              'result': 'not improved', 'result_quote': quote('Pain not improved')}
    facts = {'injury': UNCLEAR, 'nerve_finding': nerve_finding, 'degenerative': UNCLEAR, 'courses': [course]}
    return 'check_criteria', {'payer': payer, 'cpt': cpt, 'facts': facts}


MET = check(yes('Ankle reflex reduced'))
UNKNOWN = check(UNCLEAR)
MISQUOTED = check(yes('Knee jerk absent'))


def ended(day: str | None, payer: str = 'Aetna') -> dict:
    return {**COVERAGE, 'payer': payer, 'end': day}


def run(calls: list[tuple[str, dict]], *answers: str, coverage: dict = COVERAGE):
    """The run's result or the error that ended it, what each tool returned, each refusal, and the count of answers."""
    inner, seen = scripted_model(calls, *answers), []

    def capture(messages, info):
        seen.append([p for m in messages for p in m.parts])
        return inner.function(messages, info)

    try:
        result = run_event(FAX, Deps(ehr=FakeEhr([PATIENT], {'p1': [coverage]})), model=FunctionModel(capture))
    except UnexpectedModelBehavior as e:
        result = e
    returns = [p.content for p in seen[-1] if isinstance(p, ToolReturnPart)]
    refusals = [p.content for p in seen[-1] if isinstance(p, UserPromptPart)][1:]  # the first is the referral
    return result, returns, refusals, len(seen) - len(calls)


def assert_refused(calls, answer=READY, says='', **kwargs):
    result, _, refusals, answers = run(calls, answer, **kwargs)
    assert isinstance(result, UnexpectedModelBehavior)
    assert answers == 3
    assert says in refusals[0]


def test_ready_without_check_is_refused():
    assert_refused(LOOKUPS, says='check_criteria')


def test_ready_after_met_is_accepted():
    result, returns, refusals, _ = run([*LOOKUPS, MET], READY)
    assert returns[-1]['status'] == 'met'
    assert (result.outcome, result.tool_calls, refusals) == ('READY', 3, [])


def test_check_for_another_exam_does_not_count():
    assert_refused([*LOOKUPS, check(yes('Ankle reflex reduced'), cpt='73721')], says='72148')


def test_ready_after_unknown_can_become_review():
    result, returns, refusals, _ = run([*LOOKUPS, UNKNOWN], READY, REVIEW)
    assert result.outcome == 'NEEDS REVIEW'
    [refusal] = refusals
    for text in (*returns[-1]['reasons'], *returns[-1]['questions'], 'NEEDS REVIEW or MISSING DOCUMENTS'):
        assert text in refusal


def test_first_verdict_stands():
    result, returns, _, _ = run([*LOOKUPS, UNKNOWN, MET], READY)
    assert returns[-1] == returns[-2]
    assert returns[-1]['status'] == 'unknown'
    assert isinstance(result, UnexpectedModelBehavior)


def test_bad_quote_can_be_corrected_once():
    result, returns, _, _ = run([*LOOKUPS, MISQUOTED, MET], READY)
    assert 'Knee jerk absent' in returns[-2]['error'] and 'status' not in returns[-2]
    assert (returns[-1]['status'], result.outcome) == ('met', 'READY')

    _, returns, _, _ = run([*LOOKUPS, MISQUOTED, MISQUOTED, MET], REVIEW)
    assert [r['status'] for r in returns[-2:]] == ['unknown', 'unknown']


def test_check_without_criteria_is_unknown():
    _, returns, _, _ = run([check(yes('Knee jerk absent'), payer='Humana')], REVIEW)
    assert (returns[0]['status'], returns[0]['policy']) == ('unknown', None)


@pytest.mark.parametrize(('payer', 'coverage'), [
    ('Medicare', COVERAGE), ('Aetna', ended('2026-12-20')), ('Aetna', {**COVERAGE, 'start': '2026-12-22'}),
    ('Aetna', {**COVERAGE, 'start': None}), ('Aetna', {**COVERAGE, 'payer': None}), ('Humana', ended(None, 'Humana'))])
def test_ready_needs_rule_for_active_coverage(payer, coverage):
    calls = [LOOKUPS[0], ('payer_rule', {'payer': payer, 'procedure': '72148'}), MET]
    assert_refused(calls, says='coverage', coverage=coverage)


def test_ready_needs_coverage_and_rule_lookups():
    assert_refused([], says='get_coverage')
    assert_refused(LOOKUPS[:1], says='payer_rule')


def test_coverage_counts_on_its_last_day():
    assert run([*LOOKUPS, MET], READY, coverage=ended('2026-12-21'))[0].outcome == 'READY'


@pytest.mark.parametrize('payer', ['UnitedHealthcare', 'Medicare'])
def test_ready_without_criteria_unchanged(payer):
    calls = [LOOKUPS[0], ('payer_rule', {'payer': payer, 'procedure': '72148'})]
    assert run(calls, READY, coverage=ended(None, payer))[0].outcome == 'READY'


@pytest.mark.parametrize('ending', ['READY to schedule', '**READY**'])
def test_odd_title_is_sent_back(ending):
    assert_refused([*LOOKUPS, MET], f'# Referral: Maria Garcia, lumbar MRI — {ending}\n\nbody', says='title')


@pytest.mark.parametrize('outcome', ['NEEDS REVIEW', 'MISSING DOCUMENTS'])
def test_review_and_missing_are_never_refused(outcome):
    result, _, refusals, _ = run([], f'# Referral: Maria Garcia, lumbar MRI — {outcome}: call')
    assert (result.outcome, refusals) == (outcome, [])


def test_events_do_not_share_state():
    deps = Deps(ehr=FakeEhr([PATIENT], {'p1': [COVERAGE]}))
    assert run_event(FAX, deps, model=scripted_model([*LOOKUPS, MET], READY)).outcome == 'READY'
    with pytest.raises(UnexpectedModelBehavior):
        run_event(FAX, deps, model=scripted_model(LOOKUPS, READY))
