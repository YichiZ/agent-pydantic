"""Who may use the staff routes, with a stand-in for Supabase, and what the work queue's answer."""

import json
import logging
import re
from datetime import datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import logfire
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from logfire.testing import CaptureLogfire
from pydantic import TypeAdapter

from agents.intake.hosted import app as api
from agents.intake.hosted import reviews, store
from agents.intake.hosted.settings import load
from agents.intake.server import detailed, listed
from agents.intake.tests.fakes import ANA, BEN, MIA, FakeEhr, FakeSupabase, add_staff, signed_in
from agents.intake.tests.test_app import ENV, ORIGIN, PUBLISHED, SAMPLE, TestClient

JOB = f'/api/queue/{PUBLISHED["id"]}'
ANA_IS, MIA_IS = {'id': str(ANA), 'name': 'Ana'}, {'id': str(MIA), 'name': 'Mia'}
RUN = {'run': PUBLISHED['started_at'].isoformat()}
SEEN = RUN | {'seen': '2026-12-21T08:12:00Z'}  # of nothing that is there
DECISION = RUN | {'decision': 'approved', 'note': 'The clinic confirmed.', 'agent': 'wrong',
                  'agent_wrong': ['not_needed']}
BAD_DATE = 'Choose a follow-up date from tomorrow to 90 days ahead.'
NO_DATE = "Only a question to the doctor's office has a follow-up date."
BAD_AGENT = 'Say whether the agent was right.'
BAD_WRONG = 'Say what the agent got wrong, and only if it was wrong.'
REFERRAL = f'/api/referrals/{PUBLISHED["id"]}'
READ = [('GET', '/api/dashboard', None), ('GET', '/api/referrals', None), ('GET', REFERRAL, None),
        ('GET', f'{REFERRAL}/pages/1.png', None), ('GET', f'/api/runs/{PUBLISHED["id"]}', None),
        ('GET', f'/api/runs/{PUBLISHED["id"]}/pages/1.png', None), ('POST', '/api/runs', {'event_id': SAMPLE}),
        ('POST', '/api/chat', {'question': 'Why?'})]
ROUTES = [('GET', '/api/queue', None), ('GET', JOB, None), ('GET', f'{JOB}/pages/1.png', None),
          ('POST', f'{JOB}/take', RUN), ('POST', f'{JOB}/release', SEEN), ('POST', f'{JOB}/decide', DECISION),
          ('POST', f'{JOB}/reopen', SEEN)]


def in_days(days: int) -> str:
    return (datetime.now(ZoneInfo('America/New_York')).date() + timedelta(days=days)).isoformat()


@pytest.fixture
def supabase():
    return FakeSupabase()


@pytest.fixture
def app(database, public_database, supabase):
    store.publish(public_database, PUBLISHED)
    add_staff(database)
    return api.create_app(load(ENV), FakeEhr([], {}), supabase=httpx.MockTransport(supabase))


@pytest.fixture
def client(app):
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def ana(client):
    """`ana('POST', '/take', RUN)` on the task; `by` for someone else."""
    def ask(method: str, path: str = '', body=None, by: str = 'ana'):
        return client.request(method, JOB + path, json=body, headers=signed_in(by))
    return ask


# --- who gets in ---

@pytest.mark.parametrize(('method', 'path', 'body'), ROUTES + READ)
def test_only_active_staff(client, supabase, public_database, method, path, body):
    def ask(headers):
        response = client.request(method, path, json=body, headers=headers)
        return response.status_code, response.json() if response.status_code != 200 else None

    malformed = ['', 'Bearer', 'Bearer ', 'Bearer nonsense', 'Basic e30.ana.sig', 'e30.ana.sig', 'Bearer e30.ana.sig x',
                 'Bearer e30.é.sig'.encode(), 'Bearer e30.' + 'a' * 9000 + '.sig']
    for headers in ({}, *({'Authorization': value} for value in malformed)):
        assert ask(headers) == (401, {'error': 'Sign in first.'})
    assert supabase.asked == []
    assert ask(signed_in('made-up')) == (401, {'error': 'Your session has ended. Sign in again.'})
    for name in ('stranger', 'gone'):
        assert ask(signed_in(name)) == (403, {'error': 'This account has no access here.'})
    for broken in (httpx.Response(429), httpx.Response(500), httpx.Response(302), httpx.Response(404),
                   httpx.Response(200, text='<html>'), httpx.Response(200, json={}), httpx.Response(200, json=[]),
                   httpx.Response(200, json={'id': 'ana'}), httpx.ConnectTimeout('secret detail')):
        supabase.broken = broken
        status, answer = ask(signed_in('ana'))
        assert (status, 'secret' in str(answer)) == (503, False)
    assert public_database.execute('SELECT count(*) FROM intake_public.reviews').fetchone() == (0,)
    assert public_database.execute('SELECT count(*) FROM intake_public.jobs').fetchone() == (1,)


def unguarded(app) -> set[tuple[str, str]]:
    """Every route that answers without a token anything but "sign in". One that isn't a plain route counts too."""
    found = set()
    with TestClient(app, raise_server_exceptions=False) as client:
        for route in app.routes:
            path = re.sub(r'{number.*?}', '1', re.sub(r'{\w+_id.*?}', str(PUBLISHED['id']), getattr(route, 'path', '')))
            for method in getattr(route, 'methods', None) or {type(route).__name__}:
                if not isinstance(route, APIRoute) or client.request(method, path, json={}).status_code != 401:
                    found.add((method, path))
    return found


def test_every_route_but_two_needs_a_member_of_staff(app):
    assert len(app.routes) >= 15
    assert unguarded(app) == {('GET', '/health'), ('POST', '/internal/work')}
    with TestClient(app) as client:
        assert client.post('/internal/work', json={'job_id': str(PUBLISHED['id'])}).status_code == 403


@pytest.mark.parametrize('host', ['x/health?', 'x/health#', 'x/internal/work?'])
def test_a_host_header_cannot_make_a_route_look_open(client, host):
    for path in ('/api/referrals', REFERRAL, '/health/../api/referrals', '//health'):
        assert client.get(path, headers={'host': host}).status_code in (401, 404)


def test_a_new_route_is_guarded_without_asking_for_it(app):
    @app.get('/api/new')
    def new() -> dict:
        return {'patient': 'Maria Garcia'}

    @app.get('/api/health')
    def like_an_open_one() -> dict:
        return {}

    app.mount('/files', FastAPI())
    assert unguarded(app) - {('GET', '/health'), ('POST', '/internal/work')} == {('Mount', '/files')}


def test_an_unknown_id_says_nothing_to_a_stranger(client):
    for path in ('/api/queue/not-an-id', f'/api/queue/{uuid4()}'):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=signed_in('stranger')).status_code == 403
        response = client.get(path, headers=signed_in('ana'))
        assert (response.status_code, response.json()) == (404, {'error': 'This referral is not in the queue.'})


def test_supabase_is_asked_each_time_and_access_ends_at_once(client, supabase, database):
    assert [client.get('/api/queue', headers=signed_in('ana')).status_code for _ in range(2)] == [200, 200]
    [first, second] = supabase.asked
    assert str(first.url) == 'https://auth.example/auth/v1/user'
    assert (first.headers['authorization'], first.headers['apikey']) == ('Bearer e30.ana.sig', 'sb_publishable_x')
    database.execute('UPDATE intake_public.staff SET active = false')
    assert client.get('/api/queue', headers=signed_in('ana')).status_code == 403


def test_no_connection_is_held_while_supabase_answers(client, supabase, monkeypatch):
    order, connect = [], api.jobs.connect
    monkeypatch.setattr(api.jobs, 'connect', lambda: order.append('database') or connect())
    answer = supabase.__call__
    client.app.state.staff._client._transport.handler = lambda request: order.append('supabase') or answer(request)
    client.get('/api/queue', headers=signed_in('ana'))
    assert order == ['supabase', 'database', 'database']


def test_the_page_may_send_its_token(client):
    asked = {'origin': ORIGIN, 'access-control-request-method': 'POST',
             'access-control-request-headers': 'authorization,content-type'}
    assert client.options(f'{JOB}/take', headers=asked).status_code == 200
    assert client.get('/api/queue', headers={'origin': ORIGIN}).headers['access-control-allow-origin'] == ORIGIN


# --- what it answers ---

def test_from_the_list_to_a_decision_and_back(client, ana):
    seen = client.get('/api/queue', headers=signed_in('ana')).json()
    assert seen['me'] == {'id': str(ANA), 'name': 'Ana', 'role': 'employee'}
    [task] = seen['tasks']
    assert set(task) == {'id', 'event_id', 'run', 'title', 'action', 'source', 'received_at', 'maybe_urgent', 'state',
                         'review'}
    run = {'run': task['run']}  # exactly as it came
    taken = ana('POST', '/take', run).json()['task']
    assert (taken['state'], taken['review']['by']) == ('taken', ANA_IS)
    assert set(taken['review']) == {'by', 'taken_at', 'decision', 'note', 'follow_up_on', 'agent', 'agent_wrong',
                                    'decided_at', 'closed_at', 'closed_why', 'closed_by'}
    assert [taken['review'][name] for name in ('follow_up_on', 'agent', 'agent_wrong')] == [None] * 3
    refused = ana('POST', '/take', run, by='ben')
    assert (refused.status_code, refused.json()) == (409, {'error': 'Ana has taken this.'})
    done = ana('POST', '/decide', DECISION | run | {'note': '  It is settled. '}).json()['task']
    assert (done['state'], done['review']['note']) == ('done', 'It is settled.')
    assert (done['review']['agent'], done['review']['agent_wrong']) == ('wrong', ['not_needed'])
    assert ana('POST', '/reopen', run | {'seen': done['review']['taken_at']}).json()['task']['state'] == 'todo'
    opened = ana('GET').json()
    assert (opened['task']['run'], opened['job']['started_at']) == (task['run'], task['run'])
    assert [(r['closed_why'], r['closed_by']) for r in opened['history']] == [('reopened', ANA_IS)]
    held = ana('POST', '/take', run).json()['task']['review']
    assert ana('POST', '/release', run | {'seen': held['taken_at']}).json()['task']['state'] == 'todo'


def set_role(owner, person, role: str) -> None:
    owner.execute('UPDATE intake_public.staff SET role = %s WHERE user_id = %s', (role, person))


def on_screen(answer) -> dict:
    """The body that releases or reopens what this answer shows."""
    return RUN | {'seen': answer.json()['task']['review']['taken_at']}


@pytest.mark.parametrize('path', ['/release', '/reopen'])
def test_an_old_screen_changes_nothing(ana, path):
    old = on_screen(ana('POST', '/take', RUN))
    ana('POST', '/release', old)
    ana('POST', '/take', RUN, by='ben')
    refused = ana('POST', path, old, by='mia')
    assert (refused.status_code, refused.json()) == (409, {'error': 'Ben has taken this.'})
    for body in (RUN, RUN | {'seen': None}, RUN | {'seen': '2026-12-21T08:12:00'}):
        assert ana('POST', path, body, by='mia').status_code == 422
    assert ana('GET').json()['task']['review']['by']['name'] == 'Ben'


def test_a_manager_steps_in_and_the_history_says_who(client, ana):
    assert client.get('/api/queue', headers=signed_in('mia')).json()['me'] == MIA_IS | {'role': 'manager'}
    seen = on_screen(ana('POST', '/take', RUN))
    refused = ana('POST', '/release', seen, by='ben')
    assert (refused.status_code, refused.json()) == (409, {'error': 'Ana has taken this.'})
    assert ana('POST', '/decide', DECISION, by='mia').status_code == 409  # not without taking it
    assert ana('POST', '/release', seen, by='mia').json()['task']['state'] == 'todo'
    late = ana('POST', '/decide', DECISION)
    assert (late.status_code, late.json()) == (409, {'error': "You don't hold this any more. Take it first."})
    ana('POST', '/take', RUN)
    seen = on_screen(ana('POST', '/decide', DECISION))
    assert ana('POST', '/reopen', seen, by='ben').status_code == 409
    assert ana('POST', '/reopen', seen, by='mia').json()['task']['state'] == 'todo'
    assert [(r['by'], r['closed_why'], r['closed_by']) for r in ana('GET').json()['history']] == [
        (ANA_IS, 'reopened', MIA_IS), (ANA_IS, 'released', MIA_IS)]


def test_a_new_role_works_at_once(client, ana, database):
    def team(name: str):
        return client.get('/api/dashboard', headers=signed_in(name)).json()['team']

    seen = on_screen(ana('POST', '/take', RUN))
    assert team('ben') is None
    set_role(database, BEN, 'manager')
    assert team('ben')['people'][0] == ANA_IS | {'taken': 1, 'decided': 0}
    set_role(database, MIA, 'employee')
    assert team('mia') is None
    assert ana('POST', '/release', seen, by='mia').status_code == 409
    assert ana('POST', '/release', seen, by='ben').status_code == 200


# --- every referral ---

def test_every_referral(client, public_database):
    run = store.create_run(public_database, SAMPLE, PUBLISHED['pdf_path'], PUBLISHED['pdf_sha256'], str(ANA))
    ready = PUBLISHED | {'id': uuid4(), 'event_id': 'fax-new', 'decision': 'ready', 'event': PUBLISHED['event'] | {
        'event_id': 'fax-new', 'received_at': '2027-01-01T08:12:00-05:00'}}
    store.publish(public_database, ready)
    answer = client.get('/api/referrals', headers=signed_in('ana')).json()
    assert answer['me'] == ANA_IS | {'role': 'employee'}
    assert answer['referrals'] == TypeAdapter(list).dump_python([listed(ready), listed(PUBLISHED)], mode='json')
    for path in (f'/{run}', f'/{run}/pages/1.png', f'/{uuid4()}', '/not-an-id', f'/{PUBLISHED["id"]}/pages/99.png'):
        response = client.get(f'/api/referrals{path}', headers=signed_in('ana'))
        assert response.status_code == 404
        assert path.endswith('99.png') or response.json() == {'error': 'No such referral.'}


@pytest.mark.parametrize('root', ['referrals', 'runs'])
def test_a_referral_and_its_page(client, root):
    path = f'/api/{root}/{PUBLISHED["id"]}'
    job = client.get(path, headers=signed_in('ana')).json()
    for name in ('steps', 'queue_state', 'review'):  # of a run; of a referral, below
        job.pop(name, None)
    assert job == TypeAdapter(dict).dump_python(detailed(PUBLISHED, f'/api/{root}'), mode='json')
    response = client.get(job['pages'][0]['image_url'], headers=signed_in('ana'))
    assert response.content.startswith(b'\x89PNG')
    assert response.headers['cache-control'] == 'private, no-store'


def test_a_referral_says_what_people_decided(client, ana, public_database):
    def shown(job_id=PUBLISHED['id']) -> tuple:
        job = client.get(f'/api/referrals/{job_id}', headers=signed_in('ben')).json()
        return job['queue_state'], job['review']

    def queued() -> dict:
        return client.get('/api/queue', headers=signed_in('ben')).json()['tasks'][0]

    assert shown() == ('todo', None)
    ana('POST', '/take', RUN)
    assert shown() == ('taken', queued()['review']) and shown()[1]['by']['name'] == 'Ana'
    ana('POST', '/decide', RUN | {'decision': 'rejected', 'note': 'Wrong clinic.', 'agent': 'right'})
    assert shown() == ('done', queued()['review']) and shown()[1]['decision'] == 'rejected'
    ready = PUBLISHED | {'id': uuid4(), 'event_id': 'fax-ready', 'decision': 'ready'}
    store.publish(public_database, ready)
    assert shown(ready['id']) == (None, None)


def test_the_list_has_no_limit(client, public_database):
    for n in range(store.MAX_FOUND):
        store.publish(public_database, PUBLISHED | {'id': uuid4(), 'event_id': f'fax-{n}'})
    referrals = client.get('/api/referrals', headers=signed_in('ana')).json()['referrals']
    assert len(referrals) == store.MAX_FOUND + 1


# --- the queue again ---

def test_a_question_to_the_office_waits_and_is_followed_up(ana):
    ana('POST', '/take', RUN)
    question = RUN | {'decision': 'ask_office', 'note': 'Which knee?', 'agent': 'right', 'follow_up_on': in_days(1)}
    asked = ana('POST', '/decide', question).json()['task']
    assert (asked['state'], asked['review']['follow_up_on'], asked['review']['agent_wrong']) == (
        'waiting', in_days(1), [])
    refused = ana('POST', '/take', RUN, by='ben')
    assert (refused.status_code, refused.json()) == (
        409, {'error': "Ana has asked the doctor's office. Look at the question first."})
    seen = RUN | {'asked': asked['review']['taken_at']}  # exactly as it came
    assert ana('POST', '/take', seen, by='ben').json()['task']['state'] == 'taken'
    [past] = ana('GET').json()['history']
    assert (past['note'], past['follow_up_on'], past['closed_why']) == ('Which knee?', in_days(1), 'followed_up')


def test_the_page_image(client, ana):
    url = ana('GET').json()['job']['pages'][0]['image_url']
    assert url.startswith(f'{JOB}/pages/1.png?v=')
    response = client.get(url, headers=signed_in('ana'))
    assert response.content.startswith(b'\x89PNG')
    assert response.headers['cache-control'] == 'private, no-store'
    assert ana('GET', '/pages/99.png').status_code == 404


def test_a_visitors_run_is_not_in_the_queue(client, public_database):
    run = store.create_run(public_database, SAMPLE, PUBLISHED['pdf_path'], PUBLISHED['pdf_sha256'], 'ann')
    public_database.execute("UPDATE intake_public.jobs SET decision = 'needs_review', started_at = now()")
    for path in ('', '/pages/1.png'):
        assert client.get(f'/api/queue/{run}{path}', headers=signed_in('ana')).status_code == 404


@pytest.mark.parametrize('note', ['', '  \n', 'x' * 1001, 'a\x00b', None])
def test_a_decision_needs_a_note(ana, note):
    ana('POST', '/take', RUN)
    response = ana('POST', '/decide', DECISION | {'note': note})
    assert (response.status_code, response.json()) == (422, {'error': 'Write a note of 1 to 1000 characters.'})
    assert ana('POST', '/decide', DECISION | {'note': 'x' * 1000}).status_code == 200


@pytest.mark.parametrize(('change', 'message'), [
    ({'decision': 'ask_office'}, BAD_DATE),
    ({'decision': 'ask_office', 'follow_up_on': in_days(0)}, BAD_DATE),
    ({'decision': 'ask_office', 'follow_up_on': 'soon'}, BAD_DATE),
    ({'follow_up_on': in_days(3)}, NO_DATE),
    ({'agent': None}, BAD_AGENT), ({'agent': 'maybe'}, BAD_AGENT),
    ({'agent_wrong': []}, BAD_WRONG), ({'agent_wrong': ['weather']}, BAD_WRONG),
    ({'agent': 'right'}, BAD_WRONG)])
def test_an_answer_that_breaks_a_rule(ana, change, message):
    ana('POST', '/take', RUN)
    response = ana('POST', '/decide', DECISION | change)
    assert (response.status_code, response.json()) == (422, {'error': message})
    assert ana('GET').json()['task']['state'] == 'taken'


def test_an_answer_about_the_agent_is_required(ana):
    ana('POST', '/take', RUN)
    body = {name: value for name, value in DECISION.items() if name != 'agent'}
    assert ana('POST', '/decide', body).json() == {'error': BAD_AGENT}


@pytest.mark.parametrize('body', [{}, {'run': 'yesterday'},
                                  {'run': '2026-12-21T10:00:00'}, DECISION | {'decision': 'ok'}])
def test_a_body_that_is_not_valid(ana, body):
    assert ana('POST', '/decide', body).status_code == 422


def test_an_old_run_is_refused(ana):
    response = ana('POST', '/take', {'run': '0001-01-01T00:00:00+14:00'})
    assert response.status_code == 409 and 'run again' in response.json()['error']


def test_pausing_does_not_stop_the_queue(client, ana):
    object.__setattr__(client.app.state.service.settings, 'paused', True)
    assert ana('POST', '/take', RUN).status_code == 200


def test_the_database_is_down(client, ana, monkeypatch, caplog):
    def refuse(*_args):
        raise psycopg.OperationalError('at secret-host.example')

    monkeypatch.setattr(reviews, 'take', refuse)
    assert ana('POST', '/take', RUN).status_code == 503
    monkeypatch.setenv('DATABASE_URL', 'postgresql://u:secret-password@localhost:1/x')
    assert client.get('/api/queue', headers=signed_in('ana')).status_code == 503
    assert 'secret' not in caplog.text


def test_nothing_private_is_answered_logged_or_traced(client, ana, supabase, capfire: CaptureLogfire, caplog):
    caplog.set_level(logging.DEBUG)
    logfire.instrument_httpx(client.app.state.staff._client)  # as main() does for every client
    answers = [ana(method, path.removeprefix(JOB), body) for method, path, body in ROUTES[1:]]
    ana('POST', '/reopen', on_screen(ana('GET')))
    ana('POST', '/take', RUN)
    answers += [ana('POST', '/decide', DECISION | change) for change in ({'agent': 'right'}, {'agent': 'secret'}, {})]
    assert [a.status_code for a in answers[-3:]] == [422, 422, 200]
    answers += [client.get('/api/queue', headers=signed_in(name)) for name in ('ana', 'stranger', 'made-up')]
    supabase.broken = httpx.ConnectError('no route')
    answers.append(ana('GET'))
    traced = repr((capfire.exporter.exported_spans_as_dict(), capfire.log_exporter.exported_logs_as_dicts()))
    assert 'auth.example' in traced and '/api/queue/{job_id}/take' in traced
    text = ''.join(a.text + str(a.headers) for a in answers)
    for secret in ('e30.', 'secret', 'Bearer e', 'sb_publishable', PUBLISHED['pdf_path'], 'visitor'):
        assert secret not in text + traced
        assert secret not in ' '.join(r.getMessage() for r in caplog.records if r.name != 'httpcore')
    for answer in ('clinic confirmed', 'not_needed'):
        assert answer not in traced + caplog.text
    json.loads(answers[0].text)


def test_a_wrong_key_of_ours_is_not_an_ended_session(client, supabase, caplog):
    """Supabase answers 401 to a bad publishable key, and 403 to a bad token. Signing in again would not help."""
    supabase.broken = httpx.Response(401, json={'message': 'Invalid API key'})
    assert client.get('/api/queue', headers=signed_in('ana')).status_code == 503
    assert 'could not check a sign-in: 401' in caplog.text
