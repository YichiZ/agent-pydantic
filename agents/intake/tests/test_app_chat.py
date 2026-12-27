# ruff: noqa: F811 (fixtures imported from test_app)
"""The public API's chat: what an answer looks like, and what is refused, before or after the model is asked."""

import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from pydantic_ai.models.function import FunctionModel

from agents.intake.hosted import store
from agents.intake.tests.fakes import ANA, scripted_model, signed_in
from agents.intake.tests.test_app import GET, PUBLISHED, QUOTED, client, hosted, said  # noqa: F401 (fixtures)
from agents.intake.tests.test_budget import spend

BY_PATIENT = ('find_patient', {'name': 'Maria Garcia', 'birthdate': '1961-04-07'})


def ask(client, question='Why is this held?', **body):
    return client.post('/api/chat', json={'question': question, **body})


def test_an_answer_has_labels_and_boxes(hosted):
    hosted.calls = [GET, BY_PATIENT]
    hosted.answer = said(QUOTED, {'job_id': QUOTED['job_id']}, {'patient_id': 'p1'})
    with hosted.client() as client:
        response = ask(client, run_id=str(PUBLISHED['id']))
    assert response.status_code == 200
    answer = response.json()['answer']
    quoted, whole, record = answer['paragraphs'][0]['cites']
    assert (answer['not_found'], quoted['label'], quoted['page']) == (False, 'Maria Garcia, page 1', 1)
    assert len(quoted['boxes']) == 1 and len(quoted['boxes'][0]) == 4
    assert (whole['label'], whole['boxes']) == ('Maria Garcia, lumbar MRI', None)
    assert record == {'job_id': None, 'page': None, 'quote': None, 'boxes': None, 'patient_id': 'p1',
                      'label': 'Maria Garcia, patient record'}


def test_a_record_known_only_by_its_coverage_is_named_from_the_referral(hosted):
    hosted.calls, hosted.answer = [GET, ('get_coverage', {'patient_id': 'p1'})], said({'patient_id': 'p1'})
    with hosted.client() as client:
        cite = ask(client).json()['answer']['paragraphs'][0]['cites'][0]
    assert cite['label'] == 'Maria Garcia, patient record'


def test_not_found_and_unanswered(hosted):
    hosted.answer = json.dumps({'paragraphs': [], 'not_found': True})
    with hosted.client() as client:
        assert ask(client).json()['answer'] == {'not_found': True, 'paragraphs': []}
    hosted.answer = said({'job_id': str(uuid4())})  # rejected each time
    with hosted.client() as client:
        answer = ask(client).json()['answer']
    assert answer['paragraphs'] == [{'text': "I couldn't answer that from the referrals.", 'cites': []}]


def test_a_chat_continues(hosted):
    prompts = []

    def model(messages, info):
        prompts.append([part.content for m in messages for part in m.parts if part.part_kind == 'user-prompt'])
        asked = max(i for i, m in enumerate(messages) if any(p.part_kind == 'user-prompt' for p in m.parts))
        return scripted_model([GET], said(QUOTED)).function(messages[asked:], info)

    with hosted.client(FunctionModel(model)) as client:
        chat_id = ask(client, 'First?').json()['chat_id']
        assert ask(client, 'Second?', chat_id=chat_id).json()['chat_id'] == chat_id
    assert [p.partition('Question: ')[2] for p in prompts[-1]] == ['First?', 'Second?']
    assert store.count_turns(hosted.conn, UUID(chat_id)) == 2


@pytest.mark.parametrize(('question', 'status'), [
    ('x' * 500, 200), ('x' * 501, 422), ('', 422), ('   ', 422), ('a\x00b', 422), (None, 422)])
def test_question_length(client, question, status):
    response = ask(client, question)
    assert response.status_code == status
    if status == 422:
        assert response.json() == {'error': 'Ask a question of 1 to 500 characters.'}


def test_half_a_surrogate_pair_is_not_a_question(client):
    body, headers = b'{"question": "\\ud800"}', {'content-type': 'application/json'}
    response = client.post('/api/chat', content=body, headers=headers)
    assert response.status_code == 422


def test_refusals_cost_nothing(hosted, client):
    assert ask(client, chat_id=str(uuid4())).status_code == 404
    assert ask(client, run_id=str(uuid4())).status_code == 404
    chat_id = store.create_chat(hosted.conn, str(ANA))
    for _ in range(20):
        store.append_turn(hosted.conn, chat_id, [], {})
    assert ask(client, chat_id=str(chat_id)).status_code == 429
    assert hosted.rows('SELECT * FROM intake_public.usage') == []


def test_a_chat_is_only_its_own_persons(hosted, client):
    chat_id = ask(client).json()['chat_id']
    spent = hosted.rows('SELECT count(*) FROM intake_public.usage')
    ended = ask(client, chat_id=str(uuid4()))
    client.headers.update(signed_in('mia'))  # not a manager's either
    for answering in (set(), {(str(ANA), UUID(chat_id))}):  # nor does it say that Ana is waiting for an answer
        client.app.state.service.answering = answering
        other = ask(client, chat_id=chat_id)
        assert (other.status_code, other.json()) == (404, ended.json())
    assert store.count_turns(hosted.conn, UUID(chat_id)) == 1
    assert hosted.rows('SELECT count(*) FROM intake_public.usage') == spent


def test_a_question_waits_until_the_open_fax_is_read(hosted, client, public_database):
    run = store.create_run(public_database, PUBLISHED['event_id'], 'x.pdf', 'a' * 64, 'someone')
    response = ask(client, run_id=str(run))
    assert (response.status_code, response.json()['error'][:36]) == (409, 'The open fax is still being read. As')
    assert public_database.execute('SELECT count(*) FROM intake_public.usage').fetchone()[0] == 0


def test_the_31st_question_and_the_days_budget(hosted, client):
    hosted.conn.execute("""INSERT INTO intake_public.usage (day, visitor, kind, reserved_usd)
        SELECT (now() AT TIME ZONE 'utc')::date, %s, 'chat', 0 FROM generate_series(1, 30)""",
                        (str(ANA),))
    refused = ask(client)
    assert refused.status_code == 429 and '30 questions' in refused.json()['error']
    client.headers.update(signed_in('ben'))
    assert ask(client).status_code == 200
    spent = spend(hosted.conn, 'bob', 4.99, settled=False)
    busy = ask(client)
    store.settle(hosted.conn, spent, 4.99)
    used = ask(client)
    assert (busy.status_code, used.status_code) == (429, 429)
    assert 'in a minute' in busy.json()['error'] and 'used up' in used.json()['error']


def test_a_person_whose_questions_all_fail_closes_the_chat_only_for_themselves(hosted):
    def broken(_messages, _info):
        raise RuntimeError

    def ask_as(client, name):
        return client.post('/api/chat', json={'question': 'Why?'}, headers=signed_in(name)).status_code

    with hosted.client(FunctionModel(broken)) as client:
        assert [ask_as(client, 'ana') for _ in range(15)] == [503] * 4 + [429] * 11
    with hosted.client() as client:
        assert ask_as(client, 'ben') == 200


def test_a_failed_question_keeps_its_reservation(hosted, caplog):
    def broken(_messages, _info):
        raise RuntimeError('secret detail')

    with hosted.client(FunctionModel(broken)) as client:
        response = ask(client)
    assert response.status_code == 503
    assert 'secret' not in response.text + caplog.text
    assert hosted.rows('SELECT reserved_usd > 0, actual_usd FROM intake_public.usage') == [(True, None)]
    assert hosted.rows('SELECT * FROM intake_public.chats') == []


def test_a_second_question_is_refused_until_the_first_is_answered(hosted):
    asked, release = threading.Event(), threading.Event()

    async def slow(messages, info):
        asked.set()
        await asyncio.to_thread(release.wait, 10)
        return scripted_model([GET], said(QUOTED)).function(messages, info)

    chat_id = str(store.create_chat(hosted.conn, str(ANA)))
    with hosted.client(FunctionModel(slow)) as client, ThreadPoolExecutor() as pool:
        first = pool.submit(ask, client, chat_id=chat_id)
        assert asked.wait(10)
        second = ask(client, chat_id=chat_id)
        assert second.status_code == 409 and 'still being answered' in second.json()['error']
        assert client.get('/health').status_code == 200
        release.set()
        assert first.result().status_code == 200
        assert ask(client, chat_id=chat_id).status_code == 200
    assert store.count_turns(hosted.conn, UUID(chat_id)) == 2
