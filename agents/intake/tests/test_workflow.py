"""The hosted workflow against Temporal's local dev server and a local Postgres. The model is always scripted."""

import asyncio
import json
import shutil
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from genai_prices import Usage, calc_price
from google.protobuf.json_format import MessageToJson
from pydantic_ai.exceptions import (
    ModelConnectionError,
    ModelHTTPError,
    ModelRequestTimeout,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import RequestUsage
from temporalio.api.common.v1 import Payload
from temporalio.client import WorkflowHistory
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer

from agents.intake import jobs, pdf
from agents.intake.agent import Result, prompt, run_event
from agents.intake.hosted import activities as steps
from agents.intake.hosted import store
from agents.intake.hosted.activities import RUN_RESERVE_USD, Activities
from agents.intake.hosted.run import work
from agents.intake.hosted.workflow import STEPS, ReferralWorkflow
from agents.intake.ready import Deps
from agents.intake.tests.fakes import FakeEhr, scripted_model
from agents.intake.tests.test_agent import COVERAGE, EVENT, LOOKUPS, PATIENT, READY, REVIEW

EVENTS = Path(__file__).parents[1] / 'events'
HISTORIES = ('history_completed.json', 'history_failed.json')
CLI = shutil.which('temporal')
MARKERS = ('Zebulon Quillfeather', '1931-02-03', 'the zebra note says')
LEAK = ' '.join(MARKERS)


@pytest.fixture(scope='module')
def temporal():
    """run(coroutine) on the one event loop that the Temporal client belongs to, and that client."""
    if not CLI:
        pytest.skip('needs the temporal CLI')
    loop = asyncio.new_event_loop()
    env = loop.run_until_complete(WorkflowEnvironment.start_local(dev_server_existing_path=CLI,
                                                                  dev_server_log_level='never'))
    yield loop.run_until_complete, env.client
    loop.run_until_complete(env.shutdown())
    loop.close()


class Counted:
    """A model that counts its requests and first raises these errors, one a request."""

    def __init__(self, inner: FunctionModel, *errors: Exception):
        self.requests, self._errors = 0, list(errors)

        def respond(messages, info):
            self.requests += 1
            if len(self._errors) >= self.requests:
                raise self._errors[self.requests - 1]
            return inner.function(messages, info)

        self.model = FunctionModel(respond)


class Hosted:
    """One job, and what is needed to work on it. The fax is a stub: OCR has its own tests."""

    def __init__(self, temporal, conn, monkeypatch, tmp_path):
        self.run, self.client = temporal
        self.conn, self.monkeypatch, self.reads = conn, monkeypatch, 0
        self.event, self.path = EVENT, tmp_path / 'fax-1.pdf'
        self.path.write_bytes(b'%PDF')
        self.job_id = str(store.create_run(conn, 'fax-1', str(self.path), pdf.sha256(self.path), 'ann'))
        self.model = Counted(scripted_model([], REVIEW))
        monkeypatch.setattr(pdf, 'load_event', self._load)

    def _load(self, _path):
        self.reads += 1
        return self.event

    @property
    def activities(self) -> Activities:
        return Activities(jobs.connect, FakeEhr([PATIENT], {'p1': [COVERAGE]}), self.model.model)

    def fail_first(self, owner, name: str, error: Exception, times: int = 1) -> None:
        """The first calls of a function raise `error`, then it works."""
        real, calls = getattr(owner, name), []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) <= times:
                raise error
            return real(*args, **kwargs)

        self.monkeypatch.setattr(owner, name, flaky)

    def work(self) -> dict:
        self.run(work(self.client, self.activities, self.job_id))
        return self.job()

    def job(self) -> dict:
        return store.get_run(self.conn, UUID(self.job_id))

    def attempts(self) -> dict[str, int]:
        return {step['step']: step['attempts'] for step in self.job()['steps']}

    def spent(self) -> list[tuple]:
        return [(float(r), a) for r, a in self.conn.execute(
            'SELECT reserved_usd, actual_usd FROM intake_public.usage ORDER BY id').fetchall()]

    def handle(self):
        return self.client.get_workflow_handle(f'referral-{self.job_id}')

    def history(self) -> WorkflowHistory:
        return self.run(self.handle().fetch_history())


@pytest.fixture
def hosted(temporal, public_database, monkeypatch, tmp_path):
    return Hosted(temporal, public_database, monkeypatch, tmp_path)


def scheduled(history: WorkflowHistory) -> list[str]:
    return [e.activity_task_scheduled_event_attributes.activity_type.name for e in history.events
            if e.HasField('activity_task_scheduled_event_attributes')]


# --- a run ---

def test_a_run_reads_checks_and_finishes(hosted):
    job = hosted.work()

    assert (job['status'], job['decision'], job['output_md']) == ('completed', 'needs_review', REVIEW)
    assert job['event'] == EVENT.model_dump(mode='json')
    assert [(s['step'], s['attempts'], s['finished_at'] is not None) for s in job['steps']] == [
        (step, 1, True) for step in STEPS]
    assert scheduled(hosted.history()) == list(STEPS)
    assert hosted.spent() == [(RUN_RESERVE_USD, None)]  # a scripted model has no price, so the reservation stands


def test_a_known_cost_replaces_the_reservation(hosted):
    hosted.monkeypatch.setattr(steps, 'run_event', lambda *_: Result('fax-1', 'NEEDS REVIEW', REVIEW, 9.0, 0.0061, 3))
    job = hosted.work()
    assert job['cost_usd'] == 0.0061
    assert [float(actual) for _, actual in hosted.spent()] == [0.0061]


def test_the_agent_gets_the_limits(hosted):
    seen = []
    hosted.monkeypatch.setattr(steps, 'run_event', lambda *args: seen.extend(args[3:]) or Result(
        'fax-1', 'NEEDS REVIEW', REVIEW, 9.0, None, 3))
    hosted.work()
    settings, limits = seen
    assert settings == {'request_timeout': 120, 'timeout': 120, 'max_retries': 0, 'max_tokens': 4_000}
    assert (limits.request_limit, limits.per_request_input_tokens_limit) == (8, 20_000)


def test_the_codex_login_gets_no_max_tokens():
    assert 'max_tokens' in steps._settings('openai:gpt-6.1-terra')
    assert 'max_tokens' not in steps._settings('openai-codex:gpt-6.1-terra')


# --- failures ---

@pytest.mark.parametrize('step', STEPS)
def test_a_step_that_fails_once_is_tried_again(hosted, step):
    owner, name = {'read': (pdf, 'load_event'), 'agent': (steps, 'run_event'), 'finish': (store, 'finish')}[step]
    hosted.fail_first(owner, name, RuntimeError('once'))
    assert hosted.work()['status'] == 'completed'
    assert hosted.attempts() == dict.fromkeys(STEPS, 1) | {step: 2}


def test_fail_is_tried_again(hosted):
    hosted.fail_first(pdf, 'load_event', RuntimeError('always'), times=9)
    hosted.fail_first(store, 'fail', psycopg.OperationalError('once'))
    job = hosted.work()
    assert (job['status'], job['error']) == ('failed', 'The fax could not be read.')
    assert hosted.attempts() == {'read': 3}


def test_an_agent_that_fails_twice_fails_the_job(hosted):
    hosted.model = Counted(scripted_model([], REVIEW), *[ModelHTTPError(503, 'm', LEAK)] * 2)
    job = hosted.work()
    assert (job['status'], job['error']) == ('failed', 'The referral could not be checked.')
    assert (hosted.model.requests, hosted.attempts()) == (2, {'read': 1, 'agent': 2})
    assert hosted.spent() == [(RUN_RESERVE_USD, None)] * 2  # each may have been billed


def test_a_bad_request_is_not_tried_again(hosted):
    hosted.model = Counted(scripted_model([], REVIEW), ModelHTTPError(400, 'm'))
    assert hosted.work()['status'] == 'failed'
    assert (hosted.model.requests, hosted.attempts()['agent']) == (1, 1)


@pytest.mark.parametrize(('error', 'permanent'), [
    (ModelHTTPError(400, 'm'), True), (ModelHTTPError(401, 'm'), True), (ModelHTTPError(404, 'm'), True),
    (ModelHTTPError(408, 'm'), False), (ModelHTTPError(429, 'm'), False), (ModelHTTPError(529, 'm'), False),
    (ModelRequestTimeout('m', 120), False), (ModelConnectionError('m', 'reset'), False),
    (UsageLimitExceeded('8 requests'), True), (UnexpectedModelBehavior('refused'), True), (UserError('no key'), True),
    (psycopg.OperationalError('gone'), False)])
def test_which_errors_another_try_can_fix(error, permanent):
    assert steps._permanent(error) is permanent


def test_ready_without_support_ends_as_in_the_terminal(hosted):
    """The terminal gives the model three answers, then fails the event."""
    hosted.model = Counted(scripted_model(LOOKUPS, READY))
    with pytest.raises(UnexpectedModelBehavior):
        run_event(EVENT, Deps(ehr=FakeEhr([PATIENT], {'p1': [COVERAGE]})), model=hosted.model.model)
    in_terminal, hosted.model.requests = hosted.model.requests, 0

    assert hosted.work()['status'] == 'failed'
    assert hosted.model.requests == in_terminal
    assert hosted.attempts()['agent'] == 1


def test_a_reached_limit_says_so_and_is_not_tried_again(hosted):
    store.reserve(hosted.conn, 'bob', 'run', store.DAILY_USD - 0.01)
    job = hosted.work()
    assert job['status'] == 'failed'
    assert job['error'].startswith("Today's budget")
    assert (hosted.model.requests, hosted.attempts()['agent']) == (0, 1)


def test_a_changed_pdf_is_refused(hosted):
    hosted.path.write_bytes(b'%PDF another')
    assert hosted.work()['status'] == 'failed'
    assert (hosted.reads, hosted.attempts()) == (0, {'read': 1})


def test_an_ended_job_is_not_run(hosted):
    store.fail(hosted.conn, UUID(hosted.job_id), 'It never started.')
    assert hosted.work()['error'] == 'It never started.'
    assert (hosted.reads, hosted.model.requests) == (0, 0)


# --- starting again ---

def test_a_saved_answer_is_not_paid_for_again(hosted):
    saved = Result('fax-1', 'READY', READY, 9.0, 0.006, 3)
    store.end_step(hosted.conn, UUID(hosted.job_id), 'agent', asdict(saved), 0.006)
    job = hosted.work()
    assert (job['status'], job['output_md']) == ('completed', READY)
    assert (hosted.model.requests, hosted.spent()) == (0, [])


def test_two_calls_at_once_and_one_later_share_one_run(hosted):
    both = hosted.activities

    async def twice():
        await asyncio.gather(*(work(hosted.client, both, hosted.job_id) for _ in range(2)))

    hosted.run(twice())
    first = hosted.job()
    assert first['status'] == 'completed'
    assert hosted.work() == first
    assert (hosted.reads, hosted.model.requests) == (1, 1)

    async def runs():
        return [w async for w in hosted.client.list_workflows(f"WorkflowId = 'referral-{hosted.job_id}'")]

    assert len(hosted.run(runs())) == 1


@pytest.mark.parametrize('waiting', [False, True], ids=['next comes later', 'next waits already'])
def test_a_cancelled_call_leaves_at_once_and_the_next_carries_on(hosted, waiting):
    asked, release = threading.Event(), threading.Event()
    inner = scripted_model([], REVIEW)

    def respond(messages, info):
        if not asked.is_set():
            asked.set()
            release.wait(60)  # a model request that nothing interrupts
        return inner.function(messages, info)

    hosted.model = Counted(FunctionModel(respond))

    async def cancel_while_asking():
        call = asyncio.create_task(work(hosted.client, hosted.activities, hosted.job_id))
        assert await asyncio.to_thread(asked.wait, 30)
        others = [asyncio.create_task(work(hosted.client, hosted.activities, hosted.job_id))] if waiting else []
        await asyncio.sleep(1)
        assert not any(c.done() for c in [call, *others])
        start = time.monotonic()
        call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await call
        took = time.monotonic() - start
        assert hosted.job()['status'] == 'in_progress'
        await asyncio.gather(*others)
        return took

    try:
        assert hosted.run(cancel_while_asking()) < 5
        assert hosted.work()['status'] == 'completed'
        assert hosted.attempts() == {'read': 1, 'agent': 2, 'finish': 1}
    finally:
        release.set()


@pytest.mark.parametrize('end', ['terminate', 'cancel'])
def test_a_workflow_ended_from_outside_still_ends_the_job(hosted, end):
    asked, release = threading.Event(), threading.Event()

    def respond(_messages, _info):
        asked.set()
        release.wait(60)
        raise ModelHTTPError(400, 'm')

    hosted.model = Counted(FunctionModel(respond))

    async def end_it():
        call = asyncio.create_task(work(hosted.client, hosted.activities, hosted.job_id))
        assert await asyncio.to_thread(asked.wait, 30)
        await getattr(hosted.handle(), end)()
        await asyncio.wait_for(call, 40)

    try:
        hosted.run(end_it())
        assert hosted.job()['error'] == 'The referral could not be checked.'
    finally:
        release.set()


# --- what Temporal sees ---

def payloads(message) -> list[Payload]:
    """Every payload anywhere in a protobuf message."""
    if isinstance(message, Payload):
        return [message]
    found = []
    for field, value in message.ListFields():
        if field.type == field.TYPE_MESSAGE:
            is_map = field.message_type.GetOptions().map_entry
            values = value.values() if is_map else value if field.is_repeated else [value]
            found += [p for v in values if hasattr(v, 'ListFields') for p in payloads(v)]
    return found


def everything(history: WorkflowHistory) -> str:
    """The history as text, with each payload decoded too: in JSON they are base64."""
    decoded = [p.data.decode(errors='replace') for event in history.events for p in payloads(event)]
    return '\n'.join([*(MessageToJson(event, ensure_ascii=False) for event in history.events), *decoded])


def leaky(hosted) -> None:
    hosted.event = EVENT.model_copy(update={'pages': [EVENT.pages[0].model_copy(update={'text': LEAK})]})
    hosted.model = Counted(scripted_model([], f'{REVIEW}\n{LEAK}'))


@pytest.mark.parametrize('failing', [None, 'read', 'agent', 'finish', 'fail'])
def test_nothing_of_the_patient_reaches_temporal(hosted, failing):
    leaky(hosted)
    error = RuntimeError(LEAK)
    error.__cause__ = ValueError(LEAK)
    owner, name = {'read': (pdf, 'load_event'), 'agent': (steps, 'run_event'), 'finish': (store, 'finish'),
                   'fail': (pdf, 'load_event'), None: (store, 'finish')}[failing]
    hosted.fail_first(owner, name, error, times=9 if failing else 0)
    if failing == 'fail':
        hosted.fail_first(store, 'fail', error, times=5)  # all its attempts; then `work` itself fails the job
    job = hosted.work()

    assert job['status'] == ('failed' if failing else 'completed')
    text = everything(hosted.history())
    assert hosted.job_id in text  # the search does look inside payloads
    assert ('RuntimeError' in text) is bool(failing)
    for marker in (*MARKERS, *LEAK.split()[:2], 'Maria', 'fax-1'):
        assert marker not in text


def test_the_search_would_find_a_leak(hosted):
    leaky(hosted)
    hosted.fail_first(pdf, 'load_event', steps.ApplicationError(LEAK, type='Leak', non_retryable=True))
    hosted.work()
    assert MARKERS[0] in everything(hosted.history())


@pytest.mark.parametrize('name', HISTORIES)
def test_a_saved_history_replays(name):
    """A run that an older version started must be able to end on this one. If this fails, use workflow.patched; save
    new histories only for a version that has never been deployed."""
    history = WorkflowHistory.from_json('referral-saved', (Path(__file__).parent / name).read_text())
    asyncio.run(Replayer(workflows=[ReferralWorkflow]).replay_workflow(history))


# --- money ---

CHARS_PER_TOKEN = 2.5  # the faxes have at least 2.6 in OpenAI's o200k_base


def spend(event, growth: int) -> tuple[float, int]:
    """What a run costs that never answers: each turn uses all its output tokens, puts `growth` of them in the history
    and makes a tool call. Also the number of requests it was allowed."""
    usages = []

    def respond(messages, info):
        tools = json.dumps([[t.name, t.description, t.parameters_json_schema] for t in info.function_tools])
        size = (len(info.instructions or '') + len(tools) + sum(len(str(p.content if hasattr(p, 'content') else p.args))
                for m in messages for p in m.parts)) / CHARS_PER_TOKEN
        usages.append(RequestUsage(input_tokens=int(size), cache_write_tokens=int(size), output_tokens=4_000))
        words = 'x' * int(growth * CHARS_PER_TOKEN)
        return ModelResponse(parts=[TextPart(words), ToolCallPart('search_patients', {
            'name': 'Garcia', 'birthdate': '1961-04-07'})], usage=usages[-1])

    with pytest.raises(UsageLimitExceeded):
        run_event(event, Deps(ehr=FakeEhr([PATIENT] * 10, {})), FunctionModel(respond), steps.SETTINGS, steps.LIMITS)
    return sum(float(calc_price(Usage(input_tokens=u.input_tokens, cache_write_tokens=u.cache_write_tokens,
                                      output_tokens=u.output_tokens), 'gpt-6.1-terra', provider_id='openai').total_price)
               for u in usages), len(usages)


@pytest.mark.skipif(not shutil.which('tesseract'), reason='needs tesseract')
def test_the_dearest_run_costs_no_more_than_its_reservation():
    faxes = sorted(EVENTS.glob('*.pdf'))
    assert len(faxes) == 42
    with ProcessPoolExecutor() as pool:
        events = list(pool.map(pdf.load_event, faxes))
    assert max(len(prompt(e)) for e in events) / CHARS_PER_TOKEN < 5_000
    runs = [spend(event, growth) for event in events for growth in (0, 1_000, 2_000, 4_000)]
    assert max(requests for _, requests in runs) == steps.MAX_REQUESTS
    assert 0.5 * RUN_RESERVE_USD < max(cost for cost, _ in runs) <= RUN_RESERVE_USD
