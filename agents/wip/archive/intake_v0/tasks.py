"""Celery tasks, step 2 of the pipeline.

poll_gmail          Beat, every 5 min: store each unread mail (raw file, row), enqueue it, mark it read
resolve_tenant(id)  a worker claims the row, runs the agent, writes the tenant and status 'done' or 'unmatched'

Every attempt of every task here is recorded in the `jobs` table: `enqueue` writes it as queued, and the Celery
signals below mark it running, then succeeded or failed. A task about one event takes it as the `event_id` keyword.
"""

import json
import logging
import os
import uuid
from pathlib import Path
from typing import Any

import logfire
from celery import Task
from celery.signals import task_postrun, task_prerun, worker_process_init

from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.agent import Deps, resolve
from agents.wip.archive.intake_v0.celery_app import app

log = logging.getLogger(__name__)


@worker_process_init.connect
def configure_logfire(**_: Any) -> None:
    # In each prefork child, after the fork. Sends traces only when LOGFIRE_TOKEN is set.
    logfire.configure(send_to_logfire='if-token-present', service_name='intake', console=False)
    logfire.instrument_pydantic_ai()


@app.task
def resolve_tenant(event_id: int) -> None:
    with db.connect() as conn:
        event = db.claim(conn, event_id)
        if event is None:
            return  # another worker has it, or it is finished
        with logfire.span('resolve_tenant {event_id}', event_id=event_id) as span:
            trace_id = span.get_span_context().trace_id  # 0 when Logfire is not configured
            db.set_trace(conn, event_id, format(trace_id, '032x') if trace_id else None)
            match = resolve(Deps(conn), event_id, event['source'], db.read_raw(event['raw_path']))
        db.finish(conn, event_id, match.tenant_id, match.client_id, match.evidence)


def enqueue(conn: Any, task: Task, event_id: int | None = None) -> str:
    """Record the job as queued, then send it. The id is made here so the row exists before any worker can start
    it; a row left `queued` with an old enqueued_at means the message never arrived."""
    task_id = str(uuid.uuid4())
    db.job_queued(conn, task_id, task.name, event_id)
    task.apply_async(kwargs={} if event_id is None else {'event_id': event_id}, task_id=task_id)
    return task_id


def store_and_enqueue(conn: Any, source: str, source_id: str, body: bytes) -> int | None:
    """The write path the webhook and poll_gmail share: raw file, then row, then a job for a new row only."""
    event_id = db.store_event(conn, source, source_id, body)
    if event_id is not None:
        enqueue(conn, resolve_tenant, event_id)
    return event_id


def is_ours(task: Task) -> bool:
    return task.name.startswith('agents.wip.archive.intake_v0.')


@task_prerun.connect
def job_started(task_id: str, task: Task, kwargs: dict[str, Any], **_: Any) -> None:
    if is_ours(task):
        with db.connect() as conn:
            db.job_started(conn, task_id, task.request.retries + 1, task.name, kwargs.get('event_id'))


@task_postrun.connect
def job_finished(task_id: str, task: Task, retval: Any, state: str, **_: Any) -> None:
    if is_ours(task):
        with db.connect() as conn:
            db.job_finished(conn, task_id, task.request.retries + 1, None if state == 'SUCCESS' else repr(retval))


@app.task
def poll_gmail() -> int:
    """Local stand-in for the Gmail API: each `*.json` in GMAIL_INBOX_DIR is one unread mail with an "id".
    Stores each, then marks it read by moving it to `read/`. A mail that is not JSON with a safe string "id" is
    moved to `bad/`, so it cannot block the mails after it. Other errors (database, Redis) still fail the poll."""
    inbox = Path(os.environ.get('GMAIL_INBOX_DIR', 'gmail_inbox'))
    (inbox / 'read').mkdir(parents=True, exist_ok=True)
    (inbox / 'bad').mkdir(exist_ok=True)
    mails = sorted(inbox.glob('*.json'))
    with db.connect() as conn:
        for path in mails:
            body = path.read_bytes()
            try:
                source_id = json.loads(body)['id']
                db.raw_key('gmail', source_id)
            except (ValueError, KeyError, TypeError):  # bad JSON, no "id", or an unsafe id
                log.warning('mail %s has no usable id; moved to bad/', path.name)
                path.replace(inbox / 'bad' / path.name)
                continue
            store_and_enqueue(conn, 'gmail', source_id, body)
            path.replace(inbox / 'read' / path.name)
    return len(mails)
