"""The happy path on real services: Redis and Postgres from docker-compose.yml, the ingest HTTP server in a thread,
and a Celery worker in-process. Only the model is scripted (`scripted.py`), so it costs nothing.

Uses Redis database 15 and a Postgres database `intake_test`, both wiped at start and end; dev data is untouched.
Run with `uv run pytest -m services agents/wip/archive/intake_v0` after `docker compose -f agents/wip/archive/intake_v0/docker-compose.yml up -d`.
"""

import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psycopg
import pytest
import redis
from celery.contrib.testing.worker import start_worker
from celery.signals import task_postrun, task_prerun
from psycopg.conninfo import make_conninfo
from pydantic_ai.models.function import FunctionModel

from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.agent import agent
from agents.wip.archive.intake_v0.celery_app import app
from agents.wip.archive.intake_v0.ingest import Handler
from agents.wip.archive.intake_v0.tasks import poll_gmail
from agents.wip.archive.intake_v0.tests.scripted import scripted_model

pytestmark = pytest.mark.services

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'
SECRET = 'test-webhook-secret'
TEST_DB = 'intake_test'
TEST_REDIS = 'redis://localhost:6379/15'
seen_statuses: list[str] = []  # what the event's row said while the model was running
ran_task_ids: set[str] = set()  # Celery task ids the worker ran


def watching_model(messages: Any, info: Any) -> Any:
    event_id = int(re.search(r'Event (\d+)', str(messages[0].parts)).group(1))
    with db.connect() as conn:
        seen_statuses.append(db.get_event(conn, event_id)['status'])
    return scripted_model(messages, info)


@pytest.fixture(scope='module')
def base_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    admin_url = db.url()
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)')
        admin.execute(f'CREATE DATABASE {TEST_DB}')
    broker = redis.Redis.from_url(TEST_REDIS)
    broker.flushdb()
    root = tmp_path_factory.mktemp('intake')
    overrides: dict[str, Any] = {}

    # The worker runs tasks in its own thread, which does not see a context var set here, so swap the model in
    # around each task, on the worker's thread.
    def enter_override(task_id: str, **_: Any) -> None:
        ran_task_ids.add(task_id)
        overrides[task_id] = agent.override(model=FunctionModel(watching_model))
        overrides[task_id].__enter__()

    def exit_override(task_id: str, **_: Any) -> None:
        overrides.pop(task_id).__exit__(None, None, None)

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv('DATABASE_URL', make_conninfo(admin_url, dbname=TEST_DB))
        patch.setenv('RAW_DIR', str(root / 'raw'))
        patch.setenv('GMAIL_INBOX_DIR', str(root / 'inbox'))
        patch.setenv('PHONE_WEBHOOK_SECRET', SECRET)
        app.conf.update(broker_url=TEST_REDIS)
        with db.connect() as conn:
            db.init(conn)
            db.seed(conn)
        task_prerun.connect(enter_override, weak=False)
        task_postrun.connect(exit_override, weak=False)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with start_worker(app, pool='solo', perform_ping_check=False):
                yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            task_prerun.disconnect(enter_override)
            task_postrun.disconnect(exit_override)
            broker.flushdb()
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(f'DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)')


def get_json(url: str) -> Any:
    with urllib.request.urlopen(url) as response:
        return json.load(response)


def post_signed(url: str, body: bytes) -> Any:
    signature = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    request = urllib.request.Request(url, data=body, headers={'X-Webhook-Signature': signature})
    with urllib.request.urlopen(request) as response:
        return json.load(response)


def wait_until_finished(base_url: str, event_id: int, timeout: float = 30) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        event = get_json(f'{base_url}/api/events/{event_id}')
        if event['status'] not in ('new', 'working'):
            return event
        time.sleep(0.2)
    raise AssertionError(f'event {event_id} not finished after {timeout}s')


def wait_for(check: Callable[[], Any], timeout: float = 30) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if value := check():
            return value
        time.sleep(0.2)
    raise AssertionError(f'timed out after {timeout}s')


def test_a_signed_phone_webhook_is_stored_resolved_and_shown(base_url: str) -> None:
    body = (FIXTURES / 'phone' / 'call_new_phone.json').read_bytes()  # unknown phone; the caller gives her name
    seen_statuses.clear()

    reply = post_signed(f'{base_url}/webhooks/phone', body)

    assert (Path(os.environ['RAW_DIR']) / 'phone' / 'call_7f3a02.json').read_bytes() == body
    event = wait_until_finished(base_url, reply['event_id'])
    assert (event['status'], event['tenant_id'], event['client_id']) == ('done', 't_cedar', 'c_2001')
    assert seen_statuses == ['working'] * len(seen_statuses) and seen_statuses  # claimed before the agent ran
    assert event['attempts'] == 1 and event['evidence'] and 'Priya Ramanathan' in event['raw']
    [job] = event['jobs']  # one resolve_tenant run, recorded from enqueue to finish
    assert (job['name'], job['status'], job['attempt'], job['error']) == (
        'agents.wip.archive.intake_v0.tasks.resolve_tenant', 'succeeded', 1, None)
    assert job['task_id'] in ran_task_ids and job['enqueued_at'] and job['started_at'] and job['finished_at']
    listing = get_json(f'{base_url}/api/events')
    assert listing['counts'].get('done', 0) >= 1
    assert any(row['id'] == event['id'] and row['status'] == 'done' for row in listing['events'])


def test_poll_gmail_stores_mail_marks_it_read_and_it_resolves(base_url: str) -> None:
    inbox = Path(os.environ['GMAIL_INBOX_DIR'])
    inbox.mkdir(parents=True, exist_ok=True)
    for path in (FIXTURES / 'gmail').glob('*.json'):
        shutil.copy(path, inbox / path.name)

    poll_gmail.delay()

    wait_for(lambda: not list(inbox.glob('*.json')))
    assert sorted(p.name for p in (inbox / 'read').glob('*.json')) == ['msg_known_email.json', 'msg_new_email.json']
    assert sorted(p.name for p in (Path(os.environ['RAW_DIR']) / 'gmail').glob('*.json')) == [
        'msg_18c2a01.json', 'msg_18c2a02.json']
    by_source_id = {row['source_id']: row for row in get_json(f'{base_url}/api/events')['events']}
    known = wait_until_finished(base_url, by_source_id['msg_18c2a01']['id'])
    new = wait_until_finished(base_url, by_source_id['msg_18c2a02']['id'])  # new address; signed with his name
    assert (known['status'], known['tenant_id'], known['client_id']) == ('done', 't_summit', 'c_3001')
    assert (new['status'], new['tenant_id'], new['client_id']) == ('done', 't_cedar', 'c_2002')
    assert [job['status'] for job in known['jobs'] + new['jobs']] == ['succeeded', 'succeeded']
    with db.connect() as conn:  # the poll is a job too, though no single event owns it
        polls = conn.execute("SELECT * FROM jobs WHERE name = 'agents.wip.archive.intake_v0.tasks.poll_gmail'").fetchall()
    assert [(job['event_id'], job['status']) for job in polls] == [(None, 'succeeded')]
    assert polls[0]['task_id'] in ran_task_ids


def test_a_failed_attempt_and_its_retry_are_separate_job_rows(base_url: str) -> None:
    with db.connect() as conn:
        db.job_queued(conn, 'task-x', 'agents.wip.archive.intake_v0.tasks.resolve_tenant', None)
        db.job_started(conn, 'task-x', 1, 'agents.wip.archive.intake_v0.tasks.resolve_tenant', None)
        db.job_finished(conn, 'task-x', 1, "TimeoutError('model')")
        db.job_started(conn, 'task-x', 2, 'agents.wip.archive.intake_v0.tasks.resolve_tenant', None)  # Celery retry, same id
        db.job_finished(conn, 'task-x', 2, None)
        rows = conn.execute("SELECT attempt, status, error, enqueued_at IS NOT NULL AS queued FROM jobs "
                            "WHERE task_id = 'task-x' ORDER BY attempt").fetchall()
    assert [tuple(row.values()) for row in rows] == [
        (1, 'failed', "TimeoutError('model')", True), (2, 'succeeded', None, False)]


def test_a_bad_mail_is_set_aside_and_the_mails_after_it_are_stored(base_url: str) -> None:
    inbox = Path(os.environ['GMAIL_INBOX_DIR'])
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / 'a_bad_json.json').write_text('{not json')
    (inbox / 'b_unsafe_id.json').write_text('{"id": "../escape"}')
    (inbox / 'c_good.json').write_text('{"id": "msg_after_bad", "from": "nobody@example.com", "body": "hello"}')

    poll_gmail.delay()

    wait_for(lambda: not list(inbox.glob('*.json')))
    assert sorted(p.name for p in (inbox / 'bad').glob('*.json')) == ['a_bad_json.json', 'b_unsafe_id.json']
    assert (inbox / 'read' / 'c_good.json').exists()
    assert (Path(os.environ['RAW_DIR']) / 'gmail' / 'msg_after_bad.json').exists()
