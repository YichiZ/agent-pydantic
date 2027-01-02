# ruff: noqa: F811 (fixtures imported from test_workflow)
"""What the agent step waits for: room in a busy page's budget, and the database when it has a paid answer to save."""

import asyncio
import threading
from dataclasses import replace
from uuid import UUID

import psycopg
import pytest

from agents.intake import jobs
from agents.intake.hosted import activities as steps
from agents.intake.hosted import store
from agents.intake.hosted.run import work
from agents.intake.tests.test_budget import spend
from agents.intake.tests.test_workflow import hosted, temporal  # noqa: F401 (fixtures)


@pytest.fixture(autouse=True)
def short_waits(monkeypatch):
    monkeypatch.setattr(steps, 'WAIT_S', 4)
    monkeypatch.setattr(steps, 'RETRY_S', 0.2)


def when_asked(hosted, then) -> None:
    """Call `then` the first time that the step finds no room."""
    real, asked = store.reserve, []

    def reserve(*args):
        try:
            return real(*args)
        except store.Busy:
            if not asked:
                asked.append(1)
                then()
            raise

    hosted.monkeypatch.setattr(store, 'reserve', reserve)


def test_a_run_waits_for_room(hosted):
    held = spend(hosted.conn, 'bob', store.DAILY_USD, settled=False)
    free = []

    def look_then_settle():
        # Whoever waits holds no lock, or this would fail after 5 s.
        with jobs.connect() as conn, conn.transaction():
            free.append(store._lock_today(conn))
        store.settle(hosted.conn, held, 0.01)

    when_asked(hosted, lambda: threading.Timer(1, look_then_settle).start())
    job = hosted.work()
    assert (job['status'], hosted.model.requests, hosted.attempts()['agent'], len(free)) == ('completed', 1, 1, 1)


def test_a_page_that_stays_busy_says_so(hosted):
    spend(hosted.conn, 'bob', store.DAILY_USD, settled=False)
    job = hosted.work()
    assert (job['status'], job['error']) == ('failed', store.BUSY[0])
    assert (hosted.model.requests, hosted.attempts()['agent']) == (0, 1)


def test_a_run_given_up_on_while_it_waits_never_pays(hosted):
    held, waiting = spend(hosted.conn, 'bob', store.DAILY_USD, settled=False), threading.Event()
    when_asked(hosted, waiting.set)

    async def end_it():
        call = asyncio.create_task(work(hosted.client, hosted.activities, hosted.job_id))
        assert await asyncio.to_thread(waiting.wait, 30)
        await hosted.handle().terminate()
        await asyncio.wait_for(call, 40)
        store.settle(hosted.conn, held, 0.01)
        await asyncio.sleep(1)

    hosted.run(end_it())
    assert (hosted.job()['status'], hosted.model.requests, len(hosted.spent())) == ('failed', 0, 1)


@pytest.mark.parametrize(('owner', 'name', 'error'), [
    (jobs, 'connect', jobs.Unavailable('away')), (store, 'end_step', psycopg.OperationalError('gone')),
    (store, 'settle', psycopg.OperationalError('gone'))])
def test_a_paid_answer_outlives_a_database_outage(hosted, owner, name, error):
    answer = steps.run_event

    def then_the_database_goes(*args):
        result = replace(answer(*args), cost_usd=0.0061)
        hosted.fail_first(owner, name, error, times=3)
        return result

    hosted.monkeypatch.setattr(steps, 'run_event', then_the_database_goes)
    # The activities were given `connect` itself, so look it up at each call.
    hosted.monkeypatch.setattr(type(hosted), 'activities', property(lambda self: steps.Activities(
        lambda: jobs.connect(), self.ehr, self.model.model)))
    job = hosted.work()
    assert (job['status'], hosted.model.requests, hosted.attempts()['agent']) == ('completed', 1, 1)
    assert [float(actual) for _, actual in hosted.spent()] == [0.0061]


def test_an_answer_is_given_up_after_the_wait(hosted):
    hosted.hurry()
    hosted.monkeypatch.setattr(steps, 'WAIT_S', 1)
    hosted.monkeypatch.setattr(store, 'end_step', real_until_agent(store.end_step))
    job = hosted.work()
    assert (job['status'], hosted.attempts()['agent']) == ('failed', 3)


def real_until_agent(real):
    def end_step(conn, job_id: UUID, step: str, *args):
        if step == 'agent':
            raise psycopg.OperationalError('gone')
        return real(conn, job_id, step, *args)

    return end_step
