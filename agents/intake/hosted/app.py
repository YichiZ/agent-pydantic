"""The public API: a visitor's runs of the committed samples, and chat about them. Synthetic data only.

    python -m agents.intake.hosted.app

Settings are in the README. Requests that wait for the database or draw a page do it in threads: the runs' heartbeats to
Temporal share the event loop with every visitor."""

import asyncio
import hmac
import logging
import os
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Annotated
from uuid import UUID

import logfire
import psycopg
import uvicorn
from anyio import CapacityLimiter, to_thread
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter
from pydantic_ai.models import Model
from starlette.concurrency import run_in_threadpool
from starlette.middleware.cors import CORSMiddleware
from temporalio.client import Client

from agents.intake import jobs
from agents.intake.chat import CHAT_RESERVE_USD, MAX_QUESTION, ChatDeps, ask
from agents.intake.hosted import store
from agents.intake.hosted.activities import Activities
from agents.intake.hosted.errors import NO_RUN, PlainErrors, add_error_handlers, log_error
from agents.intake.hosted.run import work
from agents.intake.hosted.settings import Settings, SettingsError, cleaned, load
from agents.intake.hosted.tasks import SECRET_HEADER, enqueue
from agents.intake.hosted.views import EVENTS, Sources, run_json
from agents.intake.medplum import Medplum
from agents.intake.pdf import sha256
from agents.intake.ready import Ehr
from agents.intake.server import draw_page

QUESTIONS_PER_CHAT = 20
MAX_BODY = 10_000  # bytes. A question of 500 characters, each of them escaped, fits.
# Each thread can hold a database connection, and so can each of 3 runs; Supabase's pooler gives a login 15 by default.
THREADS = 8
DRAWING = 2  # apart from those: drawing waits while a run reads its fax, and must not hold up everything else
SHUTDOWN_S = 5  # Cloud Run kills the process 10 s after asking it to stop
FOREVER = 'public, max-age=31536000, immutable'  # a job's PDF never changes, and its address holds the PDF's hash
PAUSED = 'New runs and questions are paused. The published results still work.'
NO_ANSWER = 'The question could not be answered. Try again.'

# Postgres can't store a NUL.
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION,
                                            pattern=r'^[^\x00]*$')]


class RunRequest(BaseModel):
    event_id: str


class ChatRequest(BaseModel):
    question: Question
    chat_id: UUID | None = None
    run_id: UUID | None = None


class WorkRequest(BaseModel):
    job_id: UUID


@contextmanager
def database() -> Iterator[psycopg.Connection]:
    """A connection whose errors say nothing about the database: tracing records the ones raised inside chat tools."""
    try:
        with jobs.connect() as conn:
            yield conn
    except psycopg.Error as e:
        raise jobs.Unavailable(type(e).__name__) from None


class Service:
    """What the routes share: the settings, one Temporal client, and the runs and answers in progress."""

    def __init__(self, settings: Settings, ehr: Ehr, model: Model | str):
        self.settings, self.ehr, self.model = settings, ehr, model
        self.activities = Activities(jobs.connect, ehr, model)
        self.samples = {pdf.stem: (str(pdf), sha256(pdf)) for pdf in EVENTS.glob('*.pdf')}
        self.running: set[asyncio.Task] = set()
        self.answering: set[UUID] = set()
        self._temporal: Client | None = None

    async def work(self, job_id: UUID) -> None:
        """Connects on the first run, so that the chat still works when Temporal doesn't."""
        if self._temporal is None:
            s = self.settings
            self._temporal = await Client.connect(s.temporal_address, namespace=s.temporal_namespace,
                                                  api_key=s.temporal_api_key, tls=s.temporal_api_key is not None)
        await work(self._temporal, self.activities, str(job_id))

    async def _work_here(self, job_id: UUID) -> None:
        try:
            await self.work(job_id)
        except Exception as e:
            log_error('A run failed', e)
            await run_in_threadpool(fail, job_id)

    async def queue(self, job_id: UUID) -> None:
        if self.settings.tasks_queue:
            await run_in_threadpool(enqueue, self.settings, job_id)
        else:
            task = asyncio.create_task(self._work_here(job_id))
            self.running.add(task)
            task.add_done_callback(self.running.discard)

    async def stop(self) -> None:
        for task in self.running:
            task.cancel()
        await asyncio.gather(*self.running, return_exceptions=True)

    def begin_question(self, body: ChatRequest, visitor: str) -> tuple[list[ModelMessage], int]:
        """The chat so far, and the reservation for this question. Everything that can refuse it comes first."""
        with database() as conn:
            saved = store.load_messages(conn, body.chat_id) if body.chat_id else []
            if saved is None:
                raise HTTPException(404, 'This chat has ended. Start a new one.')
            if body.chat_id and store.count_turns(conn, body.chat_id) >= QUESTIONS_PER_CHAT:
                raise HTTPException(429, f'A chat has at most {QUESTIONS_PER_CHAT} questions. Start a new one.')
            if body.run_id:
                run = store.get_run(conn, body.run_id)
                if run is None:
                    raise HTTPException(404, 'The open referral no longer exists.')
                if run['event'] is None and run['status'] in store.ACTIVE:  # "not found" would be wrong
                    raise HTTPException(409, 'The open fax is still being read. Ask again when its pages appear.')
            history = ModelMessagesTypeAdapter.validate_python(saved)
            return history, store.reserve(conn, visitor, 'chat', CHAT_RESERVE_USD)

    async def answer(self, body: ChatRequest, visitor: str) -> dict:
        history, reservation = await run_in_threadpool(self.begin_question, body, visitor)
        sources = Sources(database, self.ehr)
        try:
            answer, turn, cost = await ask(body.question, history, ChatDeps(
                ehr=sources, find=sources.find, get=sources.get, run_id=body.run_id), self.model)
        except Exception as e:  # the reservation stands: OpenAI may have billed it
            log_error('A question failed', e)
            raise HTTPException(503, NO_ANSWER) from None
        shown = await run_in_threadpool(sources.answer_json, answer)
        return {'chat_id': await run_in_threadpool(save_turn, body.chat_id, visitor, reservation, turn, shown, cost),
                'answer': shown}


def save_turn(chat_id: UUID | None, visitor: str, reservation: int, turn: list[ModelMessage], answer: dict,
              cost: float | None) -> UUID:
    with database() as conn:
        store.settle(conn, reservation, cost)
        with conn.transaction():
            chat_id = chat_id or store.create_chat(conn, visitor)
            store.append_turn(conn, chat_id, ModelMessagesTypeAdapter.dump_python(turn, mode='json'), answer, cost)
    return chat_id


def create_run(event_id: str, pdf: tuple[str, str], visitor: str) -> UUID:
    with database() as conn:
        return store.create_run(conn, event_id, *pdf, visitor)


def fail(job_id: UUID) -> None:
    with database() as conn:
        store.fail(conn, job_id, 'The run could not be started. Try again.')


def find_run(job_id: UUID) -> dict:
    with database() as conn:
        job = store.get_run(conn, job_id)
    if job is None:
        raise HTTPException(404, NO_RUN)
    return job


def can_work(job_id: UUID) -> bool:
    """Not for a job that ended, was lost or never was: Cloud Tasks would call again for any answer but a 2xx."""
    with database() as conn:
        return store.get_active(conn, job_id) is not None


def draw(job_id: UUID, number: int) -> bytes:
    return draw_page(find_run(job_id), number)


def service_of(request: Request) -> Service:
    return request.app.state.service


async def visitor_of(request: Request) -> str:
    """Cloud Run adds the caller's real address after whatever the caller wrote in the header."""
    forwarded = ','.join(request.headers.getlist('x-forwarded-for'))
    address = forwarded.rpartition(',')[2] or (request.client.host if request.client else '')
    return service_of(request).settings.visitor(address)


async def not_paused(request: Request) -> None:
    if service_of(request).settings.paused:
        raise HTTPException(503, PAUSED)


async def from_tasks(request: Request) -> None:
    given = request.headers.get(SECRET_HEADER, '')
    if not hmac.compare_digest(given.encode(), service_of(request).settings.work_secret.encode()):
        raise HTTPException(403, 'Forbidden.')


Visitor = Annotated[str, Depends(visitor_of)]


def add_routes(app: FastAPI, service: Service) -> None:
    @app.get('/health')
    async def health() -> dict:
        return {'status': 'ok'}

    @app.post('/api/runs', status_code=202, dependencies=[Depends(not_paused)])
    async def start_run(body: RunRequest, visitor: Visitor) -> dict:
        if body.event_id not in service.samples:
            raise HTTPException(404, 'No such sample.')
        job_id = await run_in_threadpool(create_run, body.event_id, service.samples[body.event_id], visitor)
        try:
            await service.queue(job_id)
        except Exception as e:
            log_error('A run could not be queued', e)
            await run_in_threadpool(fail, job_id)
            raise HTTPException(503, 'The run could not be started. Try again.') from None
        return {'id': job_id}

    @app.get('/api/runs/{job_id}')
    def get_run(job_id: UUID) -> dict:
        return run_json(find_run(job_id))

    drawing = CapacityLimiter(DRAWING)

    @app.get('/api/runs/{job_id}/pages/{number}.png')
    async def page_image(job_id: UUID, number: int) -> Response:
        image = await to_thread.run_sync(draw, job_id, number, limiter=drawing)
        return Response(image, media_type='image/png', headers={'Cache-Control': FOREVER})

    @app.post('/api/chat', dependencies=[Depends(not_paused)])
    async def chat(body: ChatRequest, visitor: Visitor) -> dict:
        if body.chat_id is None:
            return await service.answer(body, visitor)
        if body.chat_id in service.answering:  # both answers would continue the same history
            raise HTTPException(409, 'Your last question in this chat is still being answered. Wait for it.')
        service.answering.add(body.chat_id)
        try:
            return await service.answer(body, visitor)
        finally:
            service.answering.discard(body.chat_id)

    @app.post('/internal/work', dependencies=[Depends(from_tasks)])
    async def do_work(body: WorkRequest) -> dict:
        """An error here is a 5xx, and Cloud Tasks calls again: Temporal or the database couldn't be reached."""
        if await run_in_threadpool(can_work, body.job_id):
            await service.work(body.job_id)
        return {'status': 'ended'}


def create_app(settings: Settings, ehr: Ehr, model: Model | str | None = None) -> FastAPI:
    """`model` is for tests, which script it."""
    service = Service(settings, ehr, model or settings.model)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        to_thread.current_default_thread_limiter().total_tokens = THREADS
        yield
        await service.stop()

    # Without its schema there are no docs pages. FastAPI traces each request, without its headers, body or address; its
    # logs would add an error's message.
    app = FastAPI(title='Intake', openapi_url=None, lifespan=lifespan, max_body_size=MAX_BODY,
                  telemetry={'logs': False, 'operation_spans': False})
    app.state.service = service
    add_error_handlers(app)
    add_routes(app, service)
    app.add_middleware(PlainErrors)
    # Last, so it is the outermost, and the page can read an error too.
    app.add_middleware(CORSMiddleware, allow_origins=[settings.allowed_origin], allow_methods=['GET', 'POST'],
                       allow_headers=['Content-Type'])
    return app


def main() -> int:
    os.environ.update(cleaned(os.environ))
    try:
        settings, ehr = load(), Medplum.from_env()
    except (SettingsError, RuntimeError) as e:  # both name variables only
        print(e, file=sys.stderr)
        return 1
    logfire.configure(send_to_logfire='if-token-present', service_name='intake-public', console=False,
                      distributed_tracing=False)  # a visitor's request must not say which trace it belongs to
    logfire.instrument_pydantic_ai()
    logfire.instrument_httpx()
    logging.basicConfig(level=logging.WARNING, handlers=[logging.StreamHandler(), logfire.LogfireLoggingHandler()])
    uvicorn.run(create_app(settings, ehr), host=os.environ.get('HOST', '127.0.0.1'),
                port=int(os.environ.get('PORT', '8080')), access_log=False, proxy_headers=False, server_header=False,
                log_level='warning', timeout_graceful_shutdown=SHUTDOWN_S)
    return 0


if __name__ == '__main__':
    sys.exit(main())
