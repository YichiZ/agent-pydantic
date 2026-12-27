"""Asks Google Cloud Tasks to call /internal/work for a job. That call stays open until the run ends, so Cloud Run keeps
the processor on whatever the visitor does, and Cloud Tasks calls again if the server dies."""

import base64
import json
from uuid import UUID

import httpx

from agents.intake.hosted.settings import Settings
from agents.intake.medplum import metadata_token

API = 'https://cloudtasks.googleapis.com/v2'
SECRET_HEADER = 'x-intake-secret'
DEADLINE = '900s'  # more than the workflow's 12 minutes. Cloud Tasks allows up to 30.
ALREADY_QUEUED = 409


def enqueue(settings: Settings, job_id: UUID) -> None:
    """The task has the job's name, so a job can't be queued twice. Raises if it wasn't queued."""
    body = base64.b64encode(json.dumps({'job_id': str(job_id)}).encode()).decode()
    task = {'name': f'{settings.tasks_queue}/tasks/{job_id}', 'dispatchDeadline': DEADLINE,
            'httpRequest': {'url': f'{settings.public_url}/internal/work', 'httpMethod': 'POST', 'body': body,
                            'headers': {'Content-Type': 'application/json', SECRET_HEADER: settings.work_secret}}}
    response = httpx.post(f'{API}/{settings.tasks_queue}/tasks', json={'task': task}, timeout=10,
                          headers={'Authorization': f'Bearer {metadata_token()}'})
    if response.status_code != ALREADY_QUEUED:
        response.raise_for_status()
