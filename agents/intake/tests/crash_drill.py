"""Kill a worker in the middle of a run and check that the next one finishes the job. Free: the model is scripted.

    uv run python -m agents.intake.tests.crash_drill

Needs the temporal CLI, Tesseract and the tests' local Postgres, whose intake_public schema it replaces. It takes about
a minute and a half, most of it waiting for Temporal to notice the dead workers (30 s without a heartbeat)."""

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

import psycopg
from psycopg import sql
from pydantic_ai.models.function import FunctionModel
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment

from agents.intake import jobs, pdf
from agents.intake.hosted import store
from agents.intake.hosted.activities import Activities
from agents.intake.hosted.run import work
from agents.intake.tests.conftest import DATABASE_URL_TEST, LOCAL
from agents.intake.tests.fakes import FakeEhr, scripted_model
from agents.intake.tests.test_agent import REVIEW

FAX = Path(__file__).parents[1] / 'events' / 'email-2026-12-21-0835.pdf'
CASES = {'during the agent step': 'model', 'after its result is saved': 'settle'}  # where the first worker hangs
EXPECTED_CALLS = {'model': 2, 'settle': 1}
WAIT_SECONDS = 60
FOREVER = 3600


def hang(*_args) -> None:
    time.sleep(FOREVER)


def worker(address: str, job_id: str, calls: Path, hang_at: str) -> None:
    """The process that is killed, and the one that takes over. Each model request adds a line to `calls`."""
    answer = scripted_model([], REVIEW)

    def respond(messages, info):
        with calls.open('a') as file:
            file.write('asked\n')
        if hang_at == 'model':
            hang()
        return answer.function(messages, info)

    if hang_at == 'settle':
        store.settle = hang  # the next thing after the result is saved

    async def run() -> None:
        await work(await Client.connect(address), Activities(jobs.connect, FakeEhr([], {}), FunctionModel(respond)),
                   job_id)

    asyncio.run(run())


def start(*args: str) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, '-m', 'agents.intake.tests.crash_drill', *args],
                            env=os.environ | {'DATABASE_URL': DATABASE_URL_TEST, 'LOGFIRE_IGNORE_NO_CONFIG': '1',
                                              'PYDANTIC_AI_NO_BANNER': '1'})


def wait_until(ready: Callable[[], bool]) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not ready():
        if time.monotonic() > deadline:
            raise TimeoutError('the first worker never got to the point where it is killed')
        time.sleep(0.2)


def drill(conn: psycopg.Connection, address: str, hang_at: str, calls: Path) -> bool:
    calls.touch()
    job_id = store.create_run(conn, FAX.stem, str(FAX), pdf.sha256(FAX), 'drill')

    def steps() -> dict[str, dict]:
        return {step['step']: step for step in store.get_run(conn, job_id)['steps']}

    def reached() -> bool:
        return bool(calls.read_text()) if hang_at == 'model' else bool(steps().get('agent', {}).get('output'))

    first = start(address, str(job_id), str(calls), hang_at)
    try:
        wait_until(reached)
    finally:
        first.send_signal(signal.SIGKILL)
        first.wait()
    second = start(address, str(job_id), str(calls), '')
    second.wait(timeout=2 * WAIT_SECONDS)
    status = store.get_run(conn, job_id)['status']
    attempts = {name: step['attempts'] for name, step in steps().items()}
    asked, tries = len(calls.read_text().splitlines()), asyncio.run(temporal_attempts(address, job_id))
    print(f'  job {status}; attempts in Temporal {tries}, in the database {attempts}; model asked {asked}x')
    return (status == 'completed' and second.returncode == 0 and asked == EXPECTED_CALLS[hang_at]
            and tries == {'read': 1, 'agent': 2, 'finish': 1})


async def temporal_attempts(address: str, job_id: UUID) -> dict[str, int]:
    history = await (await Client.connect(address)).get_workflow_handle(f'referral-{job_id}').fetch_history()
    names = {e.event_id: e.activity_task_scheduled_event_attributes.activity_type.name for e in history.events
             if e.HasField('activity_task_scheduled_event_attributes')}
    started = [e.activity_task_started_event_attributes for e in history.events
               if e.HasField('activity_task_started_event_attributes')]
    return {names[s.scheduled_event_id]: s.attempt for s in started}


async def drill_all(conn: psycopg.Connection, folder: Path) -> bool:
    passed = []
    async with await WorkflowEnvironment.start_local(dev_server_existing_path=shutil.which('temporal'),
                                                     dev_server_log_level='never') as env:
        address = env.client.service_client.config.target_host
        for name, hang_at in CASES.items():
            print(f'Killed {name}:', flush=True)
            passed.append(await asyncio.to_thread(drill, conn, address, hang_at, folder / hang_at))
            print('  PASS' if passed[-1] else '  FAIL', flush=True)
    return all(passed)


def main() -> int:
    if psycopg.conninfo.conninfo_to_dict(DATABASE_URL_TEST).get('host') not in LOCAL:
        sys.exit('DATABASE_URL_TEST must be on localhost: the drill drops the intake_public schema')
    role = sql.Identifier(store.APP_ROLE)
    with psycopg.connect(DATABASE_URL_TEST, autocommit=True) as conn, TemporaryDirectory() as folder:
        clean = sql.SQL('DROP SCHEMA IF EXISTS intake_public CASCADE; DROP ROLE IF EXISTS {}').format(role)
        conn.execute(clean)
        conn.execute(sql.SQL('CREATE ROLE {}').format(role))
        try:
            store.init(conn)
            return 0 if asyncio.run(drill_all(conn, Path(folder))) else 1
        finally:
            conn.execute(clean)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        address, job, calls_file, where = sys.argv[1:]
        worker(address, job, Path(calls_file), where)
    else:
        sys.exit(main())
