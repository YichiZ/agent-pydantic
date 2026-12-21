"""The Celery app on Redis (`REDIS_URL`), with the reliability settings and the Beat schedule from the README."""

import os

from celery import Celery

app = Celery('intake', broker=os.environ.get('REDIS_URL', 'redis://localhost:6379/0'),
             include=['agents.wip.archive.intake_v0.tasks'])
app.conf.update(
    task_acks_late=True,  # ack after the task finishes: a crash means a rerun, not a loss
    task_reject_on_worker_lost=True,  # requeue when a worker process dies mid-task
    broker_transport_options={'visibility_timeout': 3600},  # seconds; longer than the slowest agent run, = db.WORKING_TIMEOUT_S
    worker_prefetch_multiplier=1,  # one long task at a time per process
    task_ignore_result=True,  # progress lives in Postgres; no result backend
    broker_connection_retry_on_startup=True,
    beat_schedule={
        'poll-gmail': {'task': 'agents.wip.archive.intake_v0.tasks.poll_gmail', 'schedule': 5 * 60},
    },
)
