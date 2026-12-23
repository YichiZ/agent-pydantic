"""What the page gets as JSON: a run with its steps, and a chat answer with each citation named and located. The types
are in web/intake/src/api.ts. A row also holds the visitor's hash and a file path, so never return one as it is."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import psycopg

from agents.intake.chat import Answer, Cite
from agents.intake.citations import find, split_title
from agents.intake.hosted import store
from agents.intake.hosted.activities import ACTIVE
from agents.intake.hosted.workflow import STEPS
from agents.intake.models import Page, load_metadata
from agents.intake.ready import Ehr
from agents.intake.server import detailed

EVENTS = Path(__file__).parents[1] / 'events'
# After this long nothing is working on the run any more: its task was lost, or its workflow's 12 minutes are over.
LOST = {'pending': (timedelta(minutes=5), 'created_at', 'The run did not start. Try again.'),
        'in_progress': (timedelta(minutes=15), 'started_at', 'The run could not be finished.')}


def _with_lost(job: dict, now: datetime) -> dict:
    """The job, shown as failed if it was lost. The row stays: its task may still arrive."""
    limit, since, message = LOST.get(job['status'], (None, '', ''))
    if limit is None or now - job[since] <= limit:
        return job
    return job | {'status': 'failed', 'error': message}


def _step(name: str, row: dict | None, status: str) -> dict:
    seconds = None
    if row and row['finished_at']:
        seconds = (row['finished_at'] - row['started_at']).total_seconds()
    if status == 'completed' or seconds is not None:  # a published result has no steps, and they were all done
        shown = 'completed'
    elif row is None:
        shown = 'pending'
    else:
        shown = 'in_progress' if status in ACTIVE else 'failed'
    return {'step': name, 'status': shown, 'seconds': seconds}


def run_json(job: dict, now: datetime | None = None) -> dict:
    """`job` is from `store.get_run`. Until the fax is read, its sender and time come from the sample's own file."""
    job = _with_lost(job, now or datetime.now(UTC))
    if job['event'] is None:
        metadata = load_metadata(EVENTS / f'{job["event_id"]}.json').model_dump(mode='json')
        job = job | {'event': metadata | {'pages': []}}
    rows = {row['step']: row for row in job['steps']}
    return detailed(job, '/api/runs') | {'steps': [_step(name, rows.get(name), job['status']) for name in STEPS]}


class Sources:
    """The referrals and patient records that the chat's tools read for one question, kept to name its citations."""

    def __init__(self, database: Callable[[], AbstractContextManager[psycopg.Connection]], ehr: Ehr):
        self._database, self._ehr = database, ehr
        self._jobs: dict[UUID, dict] = {}
        self._patients: dict[str, str] = {}

    # Tools called together run in threads: each read opens its own connection, and adds to the dicts in place, because
    # replacing a dict could lose what another thread just added.
    def find(self, text: str, decision: str | None) -> tuple[int, list[dict]]:
        with self._database() as conn:
            total, found = store.find(conn, text, decision)
        for job in found:
            self._jobs.setdefault(job['id'], job)  # one that was read in full has its pages
        return total, found

    def get(self, job_id: UUID) -> dict | None:
        with self._database() as conn:
            job = store.get_run(conn, job_id)
        if job:
            self._jobs[job_id] = job
        return job

    def search_patients(self, name: str, birthdate: str) -> list[dict]:
        found = self._ehr.search_patients(name, birthdate)
        self._patients.update({patient['id']: patient['name'] for patient in found})
        return found

    def get_coverage(self, patient_id: str) -> list[dict]:
        return self._ehr.get_coverage(patient_id)

    def _title(self, job: dict) -> str:
        return split_title(job['output_md'] or '')[0] or job['event_id']

    def _patient(self, patient_id: str) -> str:
        """The record's name. If only its coverage was looked up, the referral that named the record has it."""
        if name := self._patients.get(patient_id):
            return f'{name}, patient record'
        titles = [self._title(job) for job in self._jobs.values() if patient_id in (job['output_md'] or '')]
        return f'{titles[0].split(",")[0]}, patient record' if titles else 'Patient record'

    def _cite(self, cite: Cite) -> dict:
        boxes = None
        if cite.job_id is None:
            label = self._patient(cite.patient_id)
        else:
            job = self._jobs[cite.job_id]
            label = self._title(job)
            if cite.page is not None:
                label = f'{label.split(",")[0]}, page {cite.page}'
                page = next(p for p in job['event']['pages'] if p['page'] == cite.page)
                boxes = find(cite.quote, Page.model_validate(page))[1]
        return cite.model_dump(mode='json') | {'boxes': boxes, 'label': label}

    def answer_json(self, answer: Answer) -> dict:
        return {'not_found': answer.not_found, 'paragraphs': [
            {'text': p.text, 'cites': [self._cite(cite) for cite in p.cites]} for p in answer.paragraphs]}
