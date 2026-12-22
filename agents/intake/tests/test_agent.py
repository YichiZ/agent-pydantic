from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from agents.intake.agent import Deps, outcome_of, prompt, run_event
from agents.intake.medplum import MedplumError
from agents.intake.models import Event, Page
from agents.intake.tests.fakes import FakeEhr, scripted_model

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
    ], READY)

    result = run_event(EVENT, Deps(ehr=ehr), model=model)

    assert ehr.calls == [('search_patients', 'Maria Garcia', '1961-04-07'), ('get_coverage', 'p1')]
    assert result.event_id == 'fax-1'
    assert result.outcome == 'READY'
    assert result.markdown == READY
    assert result.tool_calls == 3
    assert result.seconds >= 0
    assert result.cost_usd is None  # FunctionModel has no price


def tool_returns(calls: list[tuple[str, dict]], ehr: FakeEhr) -> list[ToolReturnPart]:
    """Runs the scripted calls and returns the tool returns the model saw."""
    inner = scripted_model(calls, READY)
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
