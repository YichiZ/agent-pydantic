import asyncio
import json
from datetime import UTC, datetime, timedelta
from functools import partial
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage

from agents.intake import chat, jobs
from agents.intake.agent import Result
from agents.intake.chat import UNANSWERED, ChatDeps, ask, find_local
from agents.intake.hosted import store
from agents.intake.medplum import MedplumError
from agents.intake.models import Event
from agents.intake.tests.fakes import FakeEhr, scripted_model
from agents.intake.tests.test_agent import COVERAGE, EVENT, PATIENT
from agents.intake.tests.test_chat_e2e import problems
from agents.intake.tests.test_citations import words

KING, OTHER, MINE = UUID(int=1), UUID(int=2), UUID(int=3)
FAX = 'Physical therapy for 2 weeks. Pain 5/10.'
SUMMARY = ('# Referral: Ethan King, lumbar MRI — NEEDS REVIEW: call the provider\n\n'
           '**Next action:** Aetna asks for 6 weeks.\n\n## Patient\nMatched.')
FIND = ('find_referrals', {'text': 'king'})
GET = ('get_referral', {'job_id': str(KING)})
PATIENTS = ('find_patient', {'name': 'Maria Garcia', 'birthdate': '1961-04-07'})
QUOTED = {'job_id': str(KING), 'page': 1, 'quote': 'therapy for 2 weeks'}


def job(job_id: UUID, visitor: str | None = None) -> dict:
    start = datetime(2026, 12, 21, tzinfo=UTC)
    event = EVENT.model_dump(mode='json') | {
        'pages': [{'page': 1, 'text': FAX, 'words': [w.model_dump() for w in words(FAX, 0.1)]}]}
    return {'id': job_id, 'event_id': 'fax-1', 'event': event, 'pdf_path': '/secret/fax.pdf', 'pdf_sha256': 'abc',
            'visitor': visitor, 'status': 'completed', 'decision': 'needs_review', 'output_md': SUMMARY,
            'error': 'secret error',
            'steps': [{'step': 'read', 'output': {'secret': 1}, 'attempts': 2, 'started_at': start,
                       'finished_at': start + timedelta(seconds=3), 'cost_usd': None}]}


def deps(ehr=None, run_id=None) -> ChatDeps:
    table = {KING: job(KING), OTHER: job(OTHER, 'hash-other'), MINE: job(MINE, 'hash-mine')}
    return ChatDeps(ehr=ehr or FakeEhr([PATIENT], {'p1': [COVERAGE]}), find=lambda _text, _decision: (1, [table[KING]]),
                    get=table.get, run_id=run_id)


def said(*cites: dict, text='Held: 2 weeks of therapy.') -> str:
    return json.dumps({'paragraphs': [{'text': text, 'cites': list(cites)}]})


NOT_FOUND = json.dumps({'paragraphs': [], 'not_found': True})


def run(calls, *answers, history=(), **kwargs):
    """The answer, and every message part the model saw."""
    inner, seen = scripted_model(calls, *answers), []

    def record(messages, info):
        seen[:] = [part for m in messages for part in m.parts]
        # The script counts this turn's responses only.
        return inner.function(messages[len(history):], info)

    answer, _, _ = asyncio.run(ask('Why is this held?', list(history), deps(**kwargs), FunctionModel(record)))
    return answer, seen


def returned(seen, tool: str):
    return [p.content for p in seen if isinstance(p, ToolReturnPart) and p.tool_name == tool]


def corrections(seen) -> str:
    """What the check told the model; it reaches the model as a user message with this tag."""
    return '\n'.join(p.content for p in seen if isinstance(p, UserPromptPart) and '<pyai:' in p.content)


@pytest.mark.parametrize(('calls', 'cite'), [
    ([GET], QUOTED), ([GET], {'job_id': str(KING)}), ([FIND], {'job_id': str(KING)}),
    ([PATIENTS], {'patient_id': 'p1'}), ([('get_coverage', {'patient_id': 'p1'})], {'patient_id': 'p1'}),
    ([[GET, PATIENTS]], QUOTED | {'patient_id': 'p1'}),
], ids=['quote', 'summary', 'search', 'patient', 'coverage', 'both'])
def test_accepts_what_the_tools_returned(calls, cite):
    answer, seen = run(calls, said(cite))
    assert answer.paragraphs[0].text == 'Held: 2 weeks of therapy.'
    assert not corrections(seen)


@pytest.mark.parametrize(('calls', 'answer', 'problem'), [
    ([], said({'job_id': str(KING)}), f'no tool returned referral {KING}'),
    ([FIND], said({'job_id': str(OTHER)}), f'no tool returned referral {OTHER}'),
    ([FIND], said(QUOTED), 'call get_referral first'),
    ([GET], said(QUOTED | {'quote': 'therapy for 6 weeks'}), 'does not say "therapy for 6 weeks"'),
    ([GET], said(QUOTED | {'page': 2}), 'has no page 2'),
    ([GET], said(QUOTED | {'quote': None}), 'needs job_id, page and quote together'),
    ([GET], said(QUOTED | {'page': None}), 'needs job_id, page and quote together'),
    ([PATIENTS], said({'patient_id': 'p1', 'page': 1, 'quote': 'x'}), 'needs job_id, page and quote together'),
    ([GET], said({}), 'needs a job_id or a patient_id'),
    ([GET], said(QUOTED, {'patient_id': 'p1'}), 'no tool returned patient p1'),
    ([('get_coverage', {'patient_id': 'p9'})], said({'patient_id': 'p9'}), 'no tool returned patient p9'),
    ([GET], said(), 'at least 1 item'),
    ([GET], json.dumps({'paragraphs': []}), 'at least one paragraph'),
    ([GET], said(QUOTED)[:-1] + ', "not_found": true}', 'not both'),
    ([], NOT_FOUND, 'Look it up'),
])
def test_rejects_an_answer_and_says_why(calls, answer, problem):
    good = said({'job_id': str(KING)}) if calls in ([FIND], [GET]) else None
    result, seen = run(calls, answer, *([good] if good else []))
    assert problem in corrections(seen)
    assert result == UNANSWERED if good is None else result.paragraphs[0].cites[0].job_id == KING


def test_a_correction_names_only_the_bad_citation():
    _, seen = run([GET], said(QUOTED, QUOTED | {'quote': 'made up'}), said(QUOTED))
    assert 'made up' in corrections(seen) and 'therapy for 2 weeks' not in corrections(seen)


@pytest.mark.parametrize('bad', [said({'job_id': str(OTHER)}), said(), 'not json'])
def test_three_rejected_answers_end_in_the_fixed_sentence(bad):
    tries = []

    def respond(_messages, _info):
        tries.append(1)
        return ModelResponse(parts=[TextPart(bad)])

    answer, turn, _ = asyncio.run(ask('Why?', [], deps(), FunctionModel(respond)))
    assert [p.text for p in answer.paragraphs] == ["I couldn't answer that from the referrals."]
    assert answer.paragraphs[0].cites == []
    assert len(tries) == 3
    assert len(turn) == 2


def test_not_found_after_looking():
    answer, _ = run([FIND], NOT_FOUND)
    assert answer.not_found and answer.paragraphs == []


def test_history_does_not_back_a_citation():
    first, turn, _ = asyncio.run(ask('Why?', [], deps(), scripted_model([GET], said(QUOTED))))
    assert first.paragraphs[0].cites[0].quote == 'therapy for 2 weeks'
    turn = ModelMessagesTypeAdapter.validate_json(ModelMessagesTypeAdapter.dump_json(turn))  # as the database keeps it
    answer, seen = run([], said(QUOTED), history=turn)
    assert answer == UNANSWERED
    assert 'call get_referral first' in corrections(seen)
    assert 'Why?' in seen[0].content and 'therapy for 2 weeks' in seen[1].content  # but the model saw the last turn


def test_old_turns_are_left_out():
    turn = [ModelRequest(parts=[UserPromptPart('q' * 6000)]), ModelResponse(parts=[TextPart('a' * 6000)])]
    kept = chat._recent(turn * 5)
    assert kept == turn * 2
    assert len(ModelMessagesTypeAdapter.dump_json(kept)) <= chat.HISTORY_CHARS


def test_only_the_open_run_of_a_visitor_is_visible():
    calls = [('get_referral', {'job_id': str(MINE)}), ('get_referral', {'job_id': str(OTHER)})]
    answer, seen = run(calls, said({'job_id': str(MINE)}), run_id=MINE)
    mine, other = returned(seen, 'get_referral')
    assert mine['summary'] == SUMMARY
    assert other == {'error': 'No such referral.'}
    assert answer.paragraphs[0].cites[0].job_id == MINE
    assert f'Open referral: {MINE}\n' in seen[0].content


def test_tools_return_no_internals():
    _, seen = run([[FIND, GET], ('get_referral', {'job_id': str(MINE)})], said(QUOTED), run_id=MINE)
    text = json.dumps([returned(seen, 'find_referrals'), returned(seen, 'get_referral')])
    for hidden in ('box', 'words', 'hash-', 'secret', 'pdf', 'reading'):
        assert hidden not in text
    row = returned(seen, 'find_referrals')[0]
    assert row['total'] == 1
    assert row['referrals'][0] == {
        'job_id': str(KING), 'referral': 'Ethan King, lumbar MRI', 'received_at': '2026-12-21T08:12:00-05:00',
        'status': 'completed', 'decision': 'needs_review', 'next_action': 'Aetna asks for 6 weeks.'}
    full = returned(seen, 'get_referral')[0]
    assert full['pages'] == [{'page': 1, 'text': FAX}]
    assert full['steps'] == [{'step': 'read', 'attempts': 2, 'seconds': 3.0}]


def test_a_run_that_has_not_read_its_fax():
    pending = job(MINE, 'me') | {'event': None, 'output_md': None, 'status': 'pending', 'decision': None, 'steps': []}
    mine = ChatDeps(ehr=None, find=None, get=lambda _id: pending, run_id=MINE)
    model = scripted_model([('get_referral', {'job_id': str(MINE)})], said({'job_id': str(MINE)}, text='It waits.'))
    assert asyncio.run(ask('Status?', [], mine, model))[0].paragraphs[0].text == 'It waits.'


@pytest.mark.parametrize('error', [MedplumError('500 down'), httpx.ConnectError('http://10.0.0.1 refused')])
def test_ehr_down_is_not_an_answer(error):
    broken = FakeEhr([], {}, error)
    answer, seen = run([PATIENTS], said({'patient_id': 'p1'}), ehr=broken)
    assert answer == UNANSWERED
    assert '10.0.0.1' not in str(returned(seen, 'find_patient'))
    assert run([PATIENTS], NOT_FOUND, ehr=broken)[0] == UNANSWERED  # nobody looked, so "not there" would be a guess


def test_too_much_text_is_refused(monkeypatch):
    monkeypatch.setattr(chat, 'TOOL_CHARS', 10)
    answer, seen = run([FIND, GET], NOT_FOUND)
    assert returned(seen, 'find_referrals') == returned(seen, 'get_referral') == [chat.TOO_MUCH]
    assert answer == UNANSWERED
    assert run([GET], said({'job_id': str(KING)}))[0] == UNANSWERED  # it never saw that referral


def test_a_failure_raises():
    def fails(_messages, _info):
        raise ModelHTTPError(500, 'm')

    for model, error in ((FunctionModel(fails), ModelHTTPError), (scripted_model([GET] * 9, ''), UsageLimitExceeded),
                         (scripted_model([('get_referral', {'job_id': 'x'})] * 4, ''), UnexpectedModelBehavior)):
        with pytest.raises(error):
            asyncio.run(ask('Why?', [], deps(), model))


def test_a_slow_answer_raises(monkeypatch):
    async def slow(_messages, _info):
        await asyncio.sleep(5)

    monkeypatch.setattr(chat, 'ANSWER_TIMEOUT_S', 0.05)
    with pytest.raises(TimeoutError):
        asyncio.run(ask('Why?', [], deps(), FunctionModel(slow)))


@pytest.mark.parametrize('question', ['', ' ', 'x' * 501])
def test_question_length(question):
    with pytest.raises(ValueError):
        asyncio.run(ask(question, [], deps(), scripted_model([], '')))


@pytest.mark.parametrize('answers', [[said(QUOTED)], [said()]], ids=['answered', 'gave up'])
def test_cost_counts_this_turn_only(answers):
    inner = scripted_model([GET], *answers)

    def respond(messages, info):
        response = inner.function(messages[2:], info)
        response.usage = RequestUsage(input_tokens=1000, output_tokens=100)
        return response

    history = [ModelRequest(parts=[UserPromptPart('q')]), ModelResponse(parts=[TextPart('a')])]
    model = FunctionModel(respond, model_name='gpt-6.1-terra')
    _, _, cost = asyncio.run(ask('Why?', history, deps(), model))
    requests = 2 if answers == [said(QUOTED)] else 4
    assert cost == pytest.approx(requests * 0.0015)


def spend(greedy_calls: int) -> float:
    """What the greediest model costs before the limits stop it: it fills every answer and reads all it may."""
    usage = []
    big = job(KING)
    big['event']['pages'][0]['text'] = 'x' * 15_000

    def respond(messages, info):
        size = (len(ModelMessagesTypeAdapter.dump_json(messages)) + len(str(info.function_tools))
                + len(str(info.model_request_parameters.output_object)) + len(chat.INSTRUCTIONS))
        earlier = sum(isinstance(m, ModelResponse) for m in messages[2:]) * chat.OUTPUT_TOKENS_PER_REQUEST
        usage.append((int(size / chat.CHARS_PER_TOKEN) + earlier, chat.OUTPUT_TOKENS_PER_REQUEST))
        return ModelResponse(parts=[ToolCallPart(*GET) for _ in range(greedy_calls)], usage=RequestUsage(
            input_tokens=usage[-1][0], output_tokens=usage[-1][1]))

    history = [ModelRequest(parts=[UserPromptPart('q')]), ModelResponse(parts=[TextPart('a' * 29_000)])]
    with pytest.raises(UsageLimitExceeded):
        asyncio.run(ask('x' * 500, history, ChatDeps(None, None, lambda _id: big), FunctionModel(respond)))
    return sum(tokens_in * 1.25 + tokens_out * 5 for tokens_in, tokens_out in usage) / 1e6


def test_reserve_covers_the_most_expensive_question():
    costs = [spend(calls) for calls in range(1, 12)]
    assert max(costs) <= chat.CHAT_RESERVE_USD <= 2 * max(costs)
    assert chat.SETTINGS['max_retries'] == 0 and chat.SETTINGS['timeout'] == 90


def test_find_local(database):
    event = Event.model_validate(EVENT.model_dump() | {'pages': [{'page': 1, 'text': FAX, 'words': words(FAX, 0.1)}]})
    job_id = jobs.start_job(database, event, '/x.pdf', 'abc')
    jobs.complete_job(database, job_id, Result('fax-1', 'NEEDS REVIEW', SUMMARY, 1.0, None, 1))
    for text, decision, total in (('', None, 1), ('King thera', 'needs_review', 1), ('ing', None, 0), ('', 'ready', 0)):
        assert find_local(database, text, decision)[0] == total
    local = ChatDeps(ehr=None, find=partial(find_local, database), get=partial(jobs.get_job, database))
    cite = QUOTED | {'job_id': str(job_id)}
    model = scripted_model([FIND, ('get_referral', {'job_id': str(job_id)})], said(cite))
    assert asyncio.run(ask('Why?', [], local, model))[0].paragraphs[0].cites[0].job_id == job_id


def test_hosted_tables(public_database):
    published = job(uuid4()) | dict.fromkeys(('seconds', 'cost_usd', 'created_at', 'started_at', 'completed_at'))
    published['created_at'] = datetime.now(UTC)
    job_id = store.publish(public_database, published)
    theirs = store.create_run(public_database, 'fax-1', '/x.pdf', 'abc', 'someone')
    hosted = ChatDeps(ehr=None, find=partial(store.find, public_database), get=partial(store.get_run, public_database))
    calls = [FIND, [('get_referral', {'job_id': str(job_id)}), ('get_referral', {'job_id': str(theirs)})]]
    model = scripted_model(calls, said({'job_id': str(theirs)}), said(QUOTED | {'job_id': str(job_id)}))
    assert asyncio.run(ask('Why?', [], hosted, model))[0].paragraphs[0].cites[0].job_id == job_id


def test_live_scoring():
    events = {KING: 'king', OTHER: 'other'}
    case = {'must': ['king'], 'only': True, 'facts': ['2 weeks'], 'quoted_pages': [[1]], 'forbidden': ['^yes']}
    score = lambda case, answer: problems(case, chat.Answer.model_validate_json(answer), events)  # noqa: E731
    assert score(case, said(QUOTED)) == []
    assert score(case, said({'job_id': str(OTHER)}, text='Yes.')) == [
        'says ^yes', 'leaves out king', 'names other', 'lacks 2 weeks', 'quotes none of pages [1]']
    assert score({'patient': 'p1'}, said(QUOTED)) == ['does not cite the patient record']
    assert score({'not_found': True}, NOT_FOUND) == score({'absent': True}, NOT_FOUND) == []
    assert score({'not_found': True}, said(QUOTED)) and score({'absent': True}, said(QUOTED))
    assert problems(case, UNANSWERED, events)
