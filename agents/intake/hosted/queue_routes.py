"""The work queue's routes. Each needs a signed-in member of staff, whose id is the one Supabase gave."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import date
from typing import Annotated
from uuid import UUID

import psycopg
from anyio import CapacityLimiter
from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, StringConstraints

from agents.intake.hosted import reviews
from agents.intake.hosted.errors import MAX_NOTE, NOT_QUEUED
from agents.intake.hosted.staff import Staff
from agents.intake.hosted.views import png
from agents.intake.server import detailed, error

# Postgres can't store a NUL.
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NOTE,
                                        pattern=r'^[^\x00]*$')]


class RunBody(BaseModel):
    run: AwareDatetime  # the started_at of the run the person is looking at


class TakeBody(RunBody):
    asked: AwareDatetime | None = None  # the taken_at of the question to the office they are looking at


class SeenBody(RunBody):
    seen: AwareDatetime  # the taken_at of the review they are looking at


class DecideBody(RunBody):
    decision: reviews.Decision
    note: Note
    agent: reviews.Verdict
    agent_wrong: list[reviews.Wrong] = []
    follow_up_on: date | None = None


def add_queue_routes(app: FastAPI, staff: Staff, database: Callable[[], AbstractContextManager[psycopg.Connection]],
                     drawing: CapacityLimiter) -> None:
    Me = Annotated[dict, Depends(staff)]

    @app.exception_handler(reviews.NotQueued)
    async def not_queued(_request: Request, _e: reviews.NotQueued) -> JSONResponse:
        return error(404, NOT_QUEUED)

    @app.exception_handler(reviews.Conflict)
    async def conflict(_request: Request, e: reviews.Conflict) -> JSONResponse:
        return error(409, str(e))

    @app.exception_handler(reviews.BrokenRule)
    async def broken_rule(_request: Request, e: reviews.BrokenRule) -> JSONResponse:
        return error(422, str(e))

    @app.get('/api/queue')
    def get_queue(me: Me) -> dict:
        with database() as conn:
            return {'me': me, 'tasks': reviews.list_tasks(conn)}

    @app.get('/api/queue/{job_id}')
    def get_task(job_id: UUID, me: Me) -> dict:
        with database() as conn:
            task, job, history = reviews.open_task(conn, job_id, me['id'])
        return {'task': task, 'job': detailed(job, '/api/queue'), 'history': history}

    def find_job(job_id: UUID) -> dict:
        with database() as conn:
            return reviews.find_job(conn, job_id)

    @app.get('/api/queue/{job_id}/pages/{number}.png')
    async def queue_page_image(job_id: UUID, number: int, _me: Me) -> Response:
        return await png(find_job, job_id, number, drawing)

    @app.post('/api/queue/{job_id}/take')
    def take(job_id: UUID, body: TakeBody, me: Me) -> dict:
        with database() as conn:
            return {'task': reviews.take(conn, job_id, me['id'], body.run, body.asked)}

    @app.post('/api/queue/{job_id}/release')
    def release(job_id: UUID, body: SeenBody, me: Me) -> dict:
        with database() as conn:
            return {'task': reviews.release(conn, job_id, me['id'], body.run, body.seen, me['role'] == 'manager')}

    @app.post('/api/queue/{job_id}/decide')
    def decide(job_id: UUID, body: DecideBody, me: Me) -> dict:
        with database() as conn:
            return {'task': reviews.decide(conn, job_id, me['id'], body.run, body.decision, body.note, body.agent,
                                           body.agent_wrong, body.follow_up_on)}

    @app.post('/api/queue/{job_id}/reopen')
    def reopen(job_id: UUID, body: SeenBody, me: Me) -> dict:
        with database() as conn:
            return {'task': reviews.reopen(conn, job_id, me['id'], body.run, body.seen, me['role'] == 'manager')}
