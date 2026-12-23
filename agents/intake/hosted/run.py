"""Run one job's workflow: start it, or join it if it was started before, and work on it until it ends."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from weakref import WeakValueDictionary

from temporalio.client import Client, WorkflowFailureError
from temporalio.common import WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.worker import Worker

from agents.intake.hosted.activities import Activities
from agents.intake.hosted.workflow import ReferralWorkflow

WORKFLOW_TIMEOUT = timedelta(minutes=12)  # less than the 15 minutes a call to the server may take
HEARTBEAT_EVERY = timedelta(seconds=10)
THREADS = 4  # one step runs at a time; spare ones in case Temporal gave up on a step that is still ending
# A job's lock, while a call works on it. The SDK refuses a second worker for the same queue in one process, so a second
# call waits, and takes over if the first is cancelled.
WORKING: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


async def work(client: Client, activities: Activities, job_id: str) -> None:
    """Returns when the workflow has ended, however it ended, with the job ended too. If this is cancelled or its
    process dies, the workflow stays, and the next call carries on after the last finished step."""
    name = f'referral-{job_id}'  # also the task queue: a job's steps go only to a worker whose request is open
    try:
        handle = await client.start_workflow(
            ReferralWorkflow.run, job_id, id=name, task_queue=name, execution_timeout=WORKFLOW_TIMEOUT,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE)
    except WorkflowAlreadyStartedError:
        handle = client.get_workflow_handle(name)
    executor = ThreadPoolExecutor(THREADS)
    lock = WORKING.setdefault(name, asyncio.Lock())
    try:
        async with lock, Worker(client, task_queue=name, workflows=[ReferralWorkflow],
                                activities=[activities.read, activities.agent, activities.finish, activities.fail],
                                activity_executor=executor, max_concurrent_activities=THREADS,
                                max_heartbeat_throttle_interval=HEARTBEAT_EVERY):
            await handle.result()
    except WorkflowFailureError:
        # The workflow's own `fail` step doesn't run if it timed out or was terminated.
        await asyncio.to_thread(activities.fail, job_id)
    finally:
        executor.shutdown(wait=False)
