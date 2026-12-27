"""The public API against a local Postgres, with a scripted model. Nothing reaches Google, Temporal Cloud or OpenAI."""

import asyncio
import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from logfire.testing import CaptureLogfire

from agents.intake import pdf
from agents.intake.hosted import app as api
from agents.intake.hosted import store, tasks
from agents.intake.hosted.settings import load
from agents.intake.tests.fakes import ANA, FakeEhr, FakeSupabase, add_staff, scripted_model, signed_in
from agents.intake.tests.test_agent import COVERAGE, EVENT, PATIENT, REVIEW
from agents.intake.tests.test_citations import words
from agents.intake.tests.test_workflow import temporal  # noqa: F401 (fixture)

SAMPLE = 'fax-2026-12-21-0812'
EVENTS = Path(__file__).parents[1] / 'events'
ORIGIN = 'https://main.example.amplifyapp.com'
SECRET = 'a-test-secret-of-more-than-32-characters'
QUEUE = 'projects/p/locations/us-central1/queues/runs'
ENV = {'DATABASE_URL': 'postgres://unused', 'TEMPORAL_ADDRESS': 'localhost:1', 'INTAKE_SECRET': SECRET,
       'ALLOWED_ORIGIN': ORIGIN, 'OPENAI_API_KEY': 'unused', 'SUPABASE_URL': 'https://auth.example/',
       'SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_x'}
PAGE = 'Physical therapy for 2 weeks.'
PUBLISHED = {
    'id': uuid4(), 'event_id': SAMPLE, 'pdf_path': str(EVENTS / f'{SAMPLE}.pdf'),
    'pdf_sha256': pdf.sha256(EVENTS / f'{SAMPLE}.pdf'), 'status': 'completed', 'decision': 'needs_review',
    'event': EVENT.model_dump(mode='json') | {'event_id': SAMPLE, 'pages': [
        {'page': 1, 'text': PAGE, 'words': [w.model_dump() for w in words(PAGE, 0.1)]}]},
    'output_md': REVIEW, 'error': None, 'seconds': 14.2, 'cost_usd': 0.006, 'created_at': datetime.now(UTC),
    'started_at': datetime.now(UTC), 'completed_at': datetime.now(UTC)}
GET = ('get_referral', {'job_id': str(PUBLISHED['id'])})
QUOTED = {'job_id': str(PUBLISHED['id']), 'page': 1, 'quote': 'therapy for 2 weeks'}


def said(*cites: dict) -> str:
    return json.dumps({'paragraphs': [{'text': 'Two weeks of therapy.', 'cites': list(cites)}]})


class Api:
    """Ana's client for an app with these settings, and the database behind it. Runs are recorded, not worked on."""

    def __init__(self, conn, monkeypatch):
        self.conn, self.worked, self._patch = conn, [], monkeypatch
        self.calls = [GET]
        self.answer = said(QUOTED)

        async def work(_self, job_id):
            self.worked.append(job_id)

        monkeypatch.setattr(api.Service, 'work', work)

    def client(self, model=None, **env) -> TestClient:
        ehr = FakeEhr([PATIENT], {'p1': [COVERAGE]})
        app = api.create_app(load(ENV | env), ehr, model or scripted_model(self.calls, self.answer),
                             httpx.MockTransport(FakeSupabase()))
        return TestClient(app, raise_server_exceptions=False, headers=signed_in('ana'))

    def rows(self, query: str) -> list[tuple]:
        return self.conn.execute(query).fetchall()

    def run(self, **columns) -> UUID:
        """A visitor's job, with these columns changed."""
        job_id = store.create_run(self.conn, SAMPLE, PUBLISHED['pdf_path'], PUBLISHED['pdf_sha256'], 'ann')
        for name, value in columns.items():
            self.conn.execute(f'UPDATE intake_public.jobs SET {name} = %s WHERE id = %s', (value, job_id))
        return job_id


@pytest.fixture
def hosted(database, public_database, monkeypatch):
    store.publish(public_database, PUBLISHED)
    add_staff(database)
    return Api(public_database, monkeypatch)


@pytest.fixture
def client(hosted):
    with hosted.client() as client:
        yield client


# --- starting a run ---

def test_start_a_run(hosted, client):
    response = client.post('/api/runs', json={'event_id': SAMPLE})
    assert response.status_code == 202
    assert response.json() == {'id': str(hosted.worked[0])}


@pytest.mark.parametrize('event_id', ['fax-from-a-clinic', '../events/' + SAMPLE, ''])
def test_only_committed_samples_run(hosted, client, event_id):
    response = client.post('/api/runs', json={'event_id': event_id})
    assert (response.status_code, response.json()) == (404, {'error': 'No such sample.'})
    assert hosted.worked == []


def test_each_persons_runs_are_limited_whatever_their_address(client, monkeypatch):
    monkeypatch.setattr(store, 'RUNS_PER_DAY', 5)

    def start(name, address='203.0.113.7'):
        return client.post('/api/runs', json={'event_id': SAMPLE},
                           headers=signed_in(name) | {'x-forwarded-for': address})

    assert [start('ana', f'203.0.113.{n}').status_code for n in range(6)] == [202] * 5 + [429]
    assert 'used your 5 runs' in start('ana').json()['error']
    assert start('ben').status_code == 202


@pytest.mark.parametrize('path', ['/api/runs', '/api/chat'])
def test_paused(hosted, path):
    with hosted.client(INTAKE_PAUSED='1') as client:
        response = client.post(path, json={'event_id': SAMPLE, 'question': 'Why?'})
        assert response.status_code == 503 and 'paused' in response.json()['error']
        assert client.get(f'/api/runs/{PUBLISHED["id"]}').status_code == 200


# --- Cloud Tasks ---

@pytest.fixture
def google(monkeypatch):
    """Stands in for the Cloud Tasks API: what was sent to it, and what it answers."""
    sent = {'status': 200, 'requests': []}

    def post(url, json, headers, timeout):
        sent['requests'].append((url, json['task'], headers))
        return httpx.Response(sent['status'], request=httpx.Request('POST', url), text='secret detail')

    monkeypatch.setattr(tasks.httpx, 'post', post)
    monkeypatch.setattr(tasks, 'metadata_token', lambda: 'token')
    return sent


def test_a_task_carries_the_job_and_opens_internal_work(hosted, google):
    with hosted.client(TASKS_QUEUE=QUEUE, PUBLIC_URL='https://api.example.com/') as client:
        job_id = client.post('/api/runs', json={'event_id': SAMPLE}).json()['id']
        [(url, task, headers)] = google['requests']
        assert url == f'https://cloudtasks.googleapis.com/v2/{QUEUE}/tasks'
        assert headers == {'Authorization': 'Bearer token'}
        assert (task['name'], task['dispatchDeadline']) == (f'{QUEUE}/tasks/{job_id}', '900s')
        request = task['httpRequest']
        assert request['url'] == 'https://api.example.com/internal/work'
        assert hosted.worked == []
        response = client.post('/internal/work', content=base64.b64decode(request['body']), headers=request['headers'])
        assert response.status_code == 200
        assert hosted.worked == [UUID(job_id)]


@pytest.mark.parametrize(('status', 'expected', 'job'), [(409, 202, 'pending'), (403, 503, 'failed'),
                                                         (500, 503, 'failed')])
def test_a_job_that_cannot_be_queued_fails(hosted, google, status, expected, job):
    google['status'] = status
    with hosted.client(TASKS_QUEUE=QUEUE, PUBLIC_URL='https://api.example.com') as client:
        response = client.post('/api/runs', json={'event_id': SAMPLE})
    assert response.status_code == expected
    assert 'secret detail' not in response.text
    assert hosted.rows('SELECT status FROM intake_public.jobs WHERE visitor IS NOT NULL') == [(job,)]


def work_header() -> dict:
    return {tasks.SECRET_HEADER: load(ENV).work_secret}


@pytest.mark.parametrize('headers', [{}, {'x-intake-secret': 'wrong'}, {'x-intake-secret': SECRET},
                                     {'x-intake-secret': 'é'.encode()}])
def test_a_wrong_secret_reveals_nothing(hosted, client, headers):
    for job_id in (str(hosted.run()), str(uuid4()), 'not-an-id'):
        response = client.post('/internal/work', json={'job_id': job_id}, headers=headers)
        assert (response.status_code, response.json()) == (403, {'error': 'Forbidden.'})
    assert hosted.worked == []


def test_the_secret_is_compared_in_constant_time(client, monkeypatch):
    compared = []
    monkeypatch.setattr(api.hmac, 'compare_digest', lambda a, b: compared.append((a, b)) or False)
    client.post('/internal/work', json={'job_id': str(uuid4())}, headers=work_header())
    assert len(compared) == 1


def test_work_that_another_try_cannot_change_is_accepted(hosted, client):
    ended = hosted.run(status='failed')
    for job_id in (ended, uuid4(), PUBLISHED['id']):
        assert client.post('/internal/work', json={'job_id': str(job_id)}, headers=work_header()).status_code == 200
    assert hosted.worked == []


@pytest.mark.parametrize(('status', 'column', 'minutes', 'error'), [
    ('pending', 'created_at', 6, 'The run did not start. Try again.'),
    ('in_progress', 'started_at', 16, 'The run could not be finished.')])
def test_a_late_task_does_not_run_what_the_page_shows_as_failed(hosted, client, status, column, minutes, error):
    job_id = hosted.run(status=status, **{column: datetime.now(UTC) - timedelta(minutes=minutes)})
    assert client.get(f'/api/runs/{job_id}').json()['error'] == error
    assert client.post('/internal/work', json={'job_id': str(job_id)}, headers=work_header()).status_code == 200
    assert hosted.worked == []
    assert hosted.rows("SELECT status, error FROM intake_public.jobs WHERE visitor IS NOT NULL") == [('failed', error)]


def test_a_second_delivery_joins_a_live_run_however_long_it_was_queued(hosted, client):
    now = datetime.now(UTC)
    job_id = hosted.run(status='in_progress', created_at=now - timedelta(minutes=30),
                        started_at=now - timedelta(minutes=11))
    assert client.post('/internal/work', json={'job_id': str(job_id)}, headers=work_header()).status_code == 200
    assert hosted.worked == [job_id]


def test_work_is_tried_again_when_temporal_is_down(hosted, client, monkeypatch, caplog):
    async def down(_self, _job_id):
        raise RuntimeError('secret detail')

    monkeypatch.setattr(api.Service, 'work', down)
    response = client.post('/internal/work', json={'job_id': str(hosted.run())}, headers=work_header())
    assert response.status_code == 500
    assert 'secret' not in response.text + caplog.text
    assert 'RuntimeError' in caplog.text


# --- following a run ---

def steps(client, job_id) -> list[tuple]:
    return [(s['step'], s['status'], s['seconds']) for s in client.get(f'/api/runs/{job_id}').json()['steps']]


def test_a_run_before_its_fax_is_read(hosted, client):
    job_id = hosted.run()
    run = client.get(f'/api/runs/{job_id}').json()
    assert set(run) == {'id', 'event_id', 'source', 'received_at', 'status', 'decision', 'title', 'action', 'error',
                        'sender', 'recipient', 'seconds', 'cost_usd', 'started_at', 'markdown', 'citations', 'pages',
                        'steps'}
    assert (run['status'], run['source'], run['sender']['fax'], run['pages']) == ('pending', 'fax', '+1-555-0142', [])
    assert steps(client, job_id) == [(name, 'pending', None) for name in ('read', 'agent', 'finish')]


def test_steps_of_a_run(hosted, client):
    job_id = hosted.run()
    store.begin_step(hosted.conn, job_id, 'read')
    assert steps(client, job_id)[0] == ('read', 'in_progress', None)
    store.end_step(hosted.conn, job_id, 'read', {})
    store.begin_step(hosted.conn, job_id, 'agent')
    read, agent, finish = steps(client, job_id)
    assert read[:2] == ('read', 'completed') and read[2] >= 0
    assert (agent, finish) == (('agent', 'in_progress', None), ('finish', 'pending', None))
    store.fail(hosted.conn, job_id, 'The referral could not be checked.')
    assert [s[1] for s in steps(client, job_id)] == ['completed', 'failed', 'pending']
    assert client.get(f'/api/runs/{job_id}').json()['error'] == 'The referral could not be checked.'


def test_a_published_result_is_a_run_too(client):
    run = client.get(f'/api/runs/{PUBLISHED["id"]}').json()
    assert (run['status'], run['title'], run['seconds']) == ('completed', 'Maria Garcia, lumbar MRI', 14.2)
    assert {s['status'] for s in run['steps']} == {'completed'}


@pytest.mark.parametrize(('status', 'column', 'minutes', 'shown'), [
    ('pending', 'created_at', 4, 'pending'), ('pending', 'created_at', 6, 'failed'),
    ('in_progress', 'started_at', 13, 'in_progress'), ('in_progress', 'started_at', 16, 'failed')])
def test_a_lost_run_shows_as_failed(hosted, client, status, column, minutes, shown):
    job_id = hosted.run(status=status, **{column: datetime.now(UTC) - timedelta(minutes=minutes)})
    run = client.get(f'/api/runs/{job_id}').json()
    assert run['status'] == shown
    assert bool(run['error']) == (shown == 'failed')


@pytest.mark.parametrize('path', [f'/api/runs/{uuid4()}', '/api/runs/not-an-id', f'/api/runs/{uuid4()}/pages/1.png',
                                  f'/api/runs/{PUBLISHED["id"]}/pages/99.png', '/docs', '/openapi.json'])
def test_not_found(client, path):
    response = client.get(path)
    assert response.status_code == 404 and response.json()['error']


def test_page_images(hosted, client):
    url = client.get(f'/api/runs/{PUBLISHED["id"]}').json()['pages'][0]['image_url']
    assert url.startswith(f'/api/runs/{PUBLISHED["id"]}/pages/1.png?v=')
    response = client.get(url)
    assert response.content.startswith(b'\x89PNG') and response.headers['content-type'] == 'image/png'
    assert response.headers['cache-control'] == 'private, no-store'


# --- every request ---

def test_no_answer_may_be_kept(client, monkeypatch):
    answers = {path: client.get(path) for path in (
        '/health', '/api/dashboard', '/api/referrals', '/api/queue', f'/api/referrals/{PUBLISHED["id"]}',
        f'/api/queue/{PUBLISHED["id"]}', f'/api/runs/{PUBLISHED["id"]}', f'/api/runs/{PUBLISHED["id"]}/pages/1.png')}
    answers |= {'chat': client.post('/api/chat', json={'question': 'Why?'}), 404: client.get('/api/runs/not-an-id'),
                401: client.get('/api/queue', headers={'authorization': ''}), 405: client.put('/api/queue'),
                403: client.get('/api/queue', headers=signed_in('stranger')), 422: client.post('/api/chat', json={}),
                413: client.post('/api/chat', content=b'x' * 20_000)}
    monkeypatch.setattr(api, 'dashboard', lambda *_: 1 / 0)
    answers[500] = client.get('/api/dashboard')
    for name, answer in answers.items():
        assert answer.status_code == (name if isinstance(name, int) else 200)
        assert answer.headers.get_list('cache-control') == ['private, no-store'], name


def test_cors_allows_only_the_page(client):
    for path in ('/health', '/api/runs/not-an-id'):  # an error too, or the page couldn't show it
        ours, theirs = (client.get(path, headers={'origin': o}).headers for o in (ORIGIN, 'https://evil.example'))
        assert ours['access-control-allow-origin'] == ORIGIN
        assert 'access-control-allow-origin' not in theirs
    asked = {'access-control-request-method': 'POST', 'access-control-request-headers': 'content-type'}
    assert client.options('/api/runs', headers={'origin': ORIGIN} | asked).status_code == 200
    assert client.options('/api/runs', headers={'origin': 'https://evil.example'} | asked).status_code == 400


def test_a_large_body_is_refused_even_without_a_length(client):
    def pieces():
        for _ in range(20):
            yield b'x' * 1000

    for body in (b'x' * 20_000, pieces()):
        assert client.post('/api/chat', content=body).status_code == 413


def test_an_unexpected_error_is_plain_and_the_page_can_read_it(client, monkeypatch, caplog):
    def broken(_job_id):
        raise ValueError('secret detail')

    monkeypatch.setattr(api, 'find_run', broken)
    response = client.get(f'/api/runs/{uuid4()}', headers={'origin': ORIGIN})
    assert (response.status_code, response.json()) == (500, {'error': 'Something went wrong. Try again.'})
    assert response.headers['access-control-allow-origin'] == ORIGIN
    assert 'secret' not in caplog.text


@pytest.mark.parametrize('error', [psycopg.OperationalError('at secret-host.example'), None])
def test_no_database(client, monkeypatch, caplog, error):
    def refuse(*_args):
        raise error

    if error:
        monkeypatch.setattr(store, 'get_run', refuse)
    else:
        monkeypatch.setenv('DATABASE_URL', 'postgresql://u:secret-password@localhost:1/x')
    response = client.get(f'/api/runs/{uuid4()}')
    assert response.status_code == 503
    assert 'secret' not in response.text + caplog.text


def test_no_response_holds_a_secret(hosted, client):
    headers = {'x-forwarded-for': '203.0.113.7'}
    started = client.post('/api/runs', json={'event_id': SAMPLE}, headers=headers)
    responses = [started, client.get(f'/api/runs/{started.json()["id"]}', headers=headers),
                 client.post('/api/chat', json={'question': 'Why?', 'run_id': str(PUBLISHED['id'])}, headers=headers),
                 client.get(f'/api/runs/{PUBLISHED["id"]}')]
    assert [r.status_code for r in responses] == [202, 200, 200, 200]
    assert hosted.rows('SELECT DISTINCT visitor FROM intake_public.jobs WHERE visitor IS NOT NULL') == [(str(ANA),)]
    text = ''.join(r.text + str(r.headers) for r in responses)
    for secret in (str(ANA), '203.0.113.7', 'postgresql://', 'Traceback', str(EVENTS), SECRET):
        assert secret not in text


def test_traces_hold_no_address_header_or_body(hosted, capfire: CaptureLogfire):
    with hosted.client() as client:
        client.post('/api/runs', json={'event_id': 'marker-body'},
                    headers={'x-forwarded-for': '203.0.113.7', 'x-marker': 'marker-header'})
        client.get(f'/api/runs/{uuid4()}')
    spans = [s for s in capfire.exporter.exported_spans_as_dict() if s['name'].startswith(('GET', 'POST'))]
    assert [(s['name'], s['attributes']['http.response.status_code']) for s in spans] == [
        ('POST /api/runs', 404), ('GET /api/runs/{job_id}', 404)]
    everything = repr((capfire.exporter.exported_spans_as_dict(), capfire.log_exporter.exported_logs_as_dicts()))
    for text in ('203.0.113.7', 'marker', str(ANA), 'Ana', 'e30.'):
        assert text not in everything


# --- the whole way, with Temporal's dev server ---

def test_a_run_from_the_request_to_its_result(database, public_database, monkeypatch, temporal):  # noqa: F811
    add_staff(database)
    monkeypatch.setattr(pdf, 'load_event', lambda _path: EVENT)
    _, connected = temporal
    settings = load(ENV | {'TEMPORAL_ADDRESS': connected.service_client.config.target_host})
    app = api.create_app(settings, FakeEhr([PATIENT], {'p1': [COVERAGE]}), scripted_model([], REVIEW),
                         httpx.MockTransport(FakeSupabase()))
    with TestClient(app, headers=signed_in('ana')) as client:
        job_id = client.post('/api/runs', json={'event_id': SAMPLE}).json()['id']
        for _ in range(100):
            run = client.get(f'/api/runs/{job_id}').json()
            if run['status'] not in ('pending', 'in_progress'):
                break
            client.portal.call(asyncio.sleep, 0.2)
    assert (run['status'], run['title']) == ('completed', 'Maria Garcia, lumbar MRI')
    assert [s['status'] for s in run['steps']] == ['completed'] * 3
