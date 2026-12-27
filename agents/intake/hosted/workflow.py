"""One referral run as a Temporal workflow. Temporal's sandbox imports this file again for each run, so it imports
nothing of ours, and it knows only the job's id: activities.py does the work and keeps every detail in the database.

A run started by an older version replays with this code: change the order of steps only behind `workflow.patched`."""

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

STEPS = ('read', 'agent', 'finish')
HEARTBEAT = timedelta(seconds=30)  # silent for this long, and the worker counts as dead
SAVE = {'start_to_close_timeout': timedelta(seconds=15), 'retry_policy': RetryPolicy(maximum_attempts=5)}
OPTIONS = {
    # The longest fax takes 11 s on a Mac. Cloud Run has one slower CPU, which up to 3 runs share.
    'read': {'start_to_close_timeout': timedelta(minutes=3), 'heartbeat_timeout': HEARTBEAT,
             'retry_policy': RetryPolicy(maximum_attempts=3)},
    # An overloaded model needs a moment: 10 s before the second try, 30 s before the third.
    'agent': {'start_to_close_timeout': timedelta(minutes=4), 'heartbeat_timeout': HEARTBEAT,
              'retry_policy': RetryPolicy(initial_interval=timedelta(seconds=10), backoff_coefficient=3,
                                          maximum_attempts=3)},
    'finish': SAVE,
    'fail': SAVE,
}


@workflow.defn
class ReferralWorkflow:
    @workflow.run
    async def run(self, job_id: str) -> None:
        try:
            for step in STEPS:
                await workflow.execute_activity(step, job_id, **OPTIONS[step])
        except ActivityError:
            await workflow.execute_activity('fail', job_id, **OPTIONS['fail'])
            raise  # so that Temporal shows the run as failed too
