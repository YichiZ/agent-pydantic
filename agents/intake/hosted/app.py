"""The staff app's API: the dashboard, every referral, new runs of the committed samples, chat about them, and the
work queue. Only for members of staff, except /health and /internal/work. Synthetic data only.

    python -m agents.intake.hosted.app

Settings are in the README. Requests that wait for the database or draw a page do it in threads: the runs' heartbeats to
Temporal share the event loop with every request."""

import asyncio
import hmac
import logging
import os
import sys
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager, suppress
from typing import Annotated
from uuid import UUID

import httpx
import logfire
import psycopg
import uvicorn
from anyio import CapacityLimiter, to_thread
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from pydantic_ai import Agent, capture_run_messages
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter
from pydantic_ai.models import Model
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send
from temporalio.client import Client

from agents.intake import jobs
from agents.intake.chat import CHAT_RESERVE_USD, MAX_QUESTION, ChatDeps, ask
from agents.intake.hosted import reviews, store
from agents.intake.hosted.activities import Activities, known_cost
from agents.intake.hosted.dashboard import dashboard
from agents.intake.hosted.errors import NO_REFERRAL, NO_RUN, NoStore, PlainErrors, add_error_handlers, log_error
from agents.intake.hosted.queue_routes import add_queue_routes
from agents.intake.hosted.run import work
from agents.intake.hosted.settings import Settings, SettingsError, cleaned, load
from agents.intake.hosted.staff import SIGN_IN, Staff, bearer
from agents.intake.hosted.tasks import SECRET_HEADER, enqueue
from agents.intake.hosted.views import EVENTS, Sources, png, run_json
from agents.intake.medplum import Medplum
from agents.intake.pdf import sha256
from agents.intake.ready import Ehr
from agents.intake.server import detailed, error, listed

QUESTIONS_PER_CHAT = 20
MAX_BODY = 10_000  # bytes. A question of 500 characters, each of them escaped, fits.
# Each thread can hold a database connection, and so can each of 3 runs. That makes 15, which is what Supabase's pooler
# gives a login by default.
THREADS = 8
DRAWING = 2  # apart from those: only one page is drawn at a time, and the wait must not hold up everything else
LOOKUPS = 2  # of the chat's tools, also apart: slow patient records must not hold up signing in
SAVE_PAUSES_S = (1, 2, 3)  # between tries to save an answer
SHUTDOWN_S = 5  # Cloud Run kills the process 10 s after asking it to stop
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
        self.answering: set[tuple[str, UUID]] = set()  # who asked, and in which chat
        self.lookups = ThreadPoolExecutor(LOOKUPS, thread_name_prefix='chat-lookup')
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
        self.lookups.shutdown(wait=False, cancel_futures=True)

    def begin_question(self, body: ChatRequest, visitor: str) -> tuple[list[ModelMessage], int]:
        """The chat so far, and the reservation for this question. Everything that can refuse it comes first."""
        with database() as conn:
            saved = store.load_messages(conn, body.chat_id, visitor) if body.chat_id else []
            if saved is None:
                raise HTTPException(404, 'This chat has ended. Start a new one.')
            if body.chat_id and store.count_turns(conn, body.chat_id) >= QUESTIONS_PER_CHAT:
                raise HTTPException(429, f'A chat has at most {QUESTIONS_PER_CHAT} questions. Start a new one.')
            if body.run_id:
                run = store.get_run(conn, body.run_id)
                if run is None:
                    raise HTTPException(404, 'The open referral no longer exists.')
                # A lost one is failed here, as the page shows it. For one still being read "not found" would be wrong.
                if run['event'] is None and store.get_active(conn, body.run_id):
                    raise HTTPException(409, 'The open fax is still being read. Ask again when its pages appear.')
            history = ModelMessagesTypeAdapter.validate_python(saved)
            return history, store.reserve(conn, visitor, 'chat', CHAT_RESERVE_USD)

    async def answer(self, body: ChatRequest, visitor: str) -> dict:
        history, reservation = await run_in_threadpool(self.begin_question, body, visitor)
        sources = Sources(database, self.ehr)
        with capture_run_messages() as messages, Agent.using_thread_executor(self.lookups):
            try:
                answer, turn, cost = await ask(body.question, history, ChatDeps(
                    ehr=sources, find=sources.find, get=sources.get, run_id=body.run_id), self.model)
            except Exception as e:
                log_error('A question failed', e)
                await run_in_threadpool(settle_failed, reservation, known_cost(e, messages))
                raise HTTPException(503, NO_ANSWER) from None
        shown = await run_in_threadpool(sources.answer_json, answer)
        return {'chat_id': await self.save(body.chat_id, visitor, reservation, turn, shown, cost), 'answer': shown}

    async def save(self, chat_id: UUID | None, *turn) -> UUID | None:
        """The chat's id. Tries again while the database is away: the answer is paid for. If that doesn't help, the
        person still gets it, but the chat goes on without it, and a new chat has no id: the next question starts one."""
        for pause in (*SAVE_PAUSES_S, None):
            try:
                return await run_in_threadpool(save_turn, chat_id, *turn)
            except jobs.Unavailable as e:
                if pause is None:
                    log_error('An answer was not saved', e)
                    return chat_id
            await asyncio.sleep(pause)


def settle_failed(reservation: int, cost: float | None) -> None:
    """Without a known cost the reservation stands: OpenAI may have billed it. So it does if the database is away."""
    if cost is not None:
        with suppress(jobs.Unavailable), database() as conn:
            store.settle(conn, reservation, cost)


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
        store.fail(conn, job_id, store.NOT_STARTED)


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


def find_referral(job_id: UUID) -> dict:
    """Only a published result: a run that someone started is not one of the clinic's referrals."""
    with database() as conn:
        job = store.get_run(conn, job_id)
    if job is None or job['visitor'] is not None:
        raise HTTPException(404, NO_REFERRAL)
    return job


def service_of(request: Request) -> Service:
    return request.app.state.service


async def not_paused(request: Request) -> None:
    if service_of(request).settings.paused:
        raise HTTPException(503, PAUSED)


def has_secret(headers: Headers, secret: str) -> bool:
    return hmac.compare_digest(headers.get(SECRET_HEADER, '').encode(), secret.encode())


async def from_tasks(request: Request) -> None:
    if not has_secret(request.headers, service_of(request).settings.work_secret):
        raise HTTPException(403, 'Forbidden.')


class Doorstep:
    """Refuses a request that shows no token or secret before its body is read. The routes' own checks come after the
    body, so without this a stranger could hold the server's 80 places by sending bodies slowly."""

    def __init__(self, app: ASGIApp, secret: str):
        self.app, self.secret = app, secret

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refusal = None
        if scope['type'] == 'http' and scope['path'] != '/health':
            headers = Headers(scope=scope)
            if scope['path'] == '/internal/work':
                refusal = None if has_secret(headers, self.secret) else error(403, 'Forbidden.')
            elif bearer(headers) is None:
                refusal = error(401, SIGN_IN)
                refusal.headers['WWW-Authenticate'] = 'Bearer'
            if refusal:
                refusal.headers['Connection'] = 'close'
        await (refusal or self.app)(scope, receive, send)


def add_referral_routes(app: FastAPI, staff: Staff, drawing: CapacityLimiter) -> None:
    Me = Annotated[dict, Depends(staff)]

    @app.get('/api/dashboard')
    def get_dashboard(me: Me) -> dict:
        with database() as conn:
            return dashboard(conn, me)

    @app.get('/api/referrals')
    def list_referrals(me: Me) -> dict:
        with database() as conn:
            return {'me': me, 'referrals': [listed(job) for job in store.find(conn, '', None, everything=True)[1]]}

    @app.get('/api/referrals/{job_id}')
    def get_referral(job_id: UUID) -> dict:
        """With what people decided: its task's state and review in the queue, or null."""
        job = find_referral(job_id)
        with database() as conn:
            task = next(iter(reviews.list_tasks(conn, job_id)), {})
        return detailed(job, '/api/referrals') | {'queue_state': task.get('state'), 'review': task.get('review')}

    @app.get('/api/referrals/{job_id}/pages/{number}.png')
    async def referral_page_image(job_id: UUID, number: int) -> Response:
        return await png(find_referral, job_id, number, drawing)


def add_routes(app: FastAPI, service: Service, staff: Staff, drawing: CapacityLimiter) -> None:
    Me = Annotated[dict, Depends(staff)]  # the limits are for each person

    @app.get('/health')
    async def health() -> dict:
        return {'status': 'ok'}

    @app.post('/api/runs', status_code=202, dependencies=[Depends(not_paused)])
    async def start_run(body: RunRequest, me: Me) -> dict:
        if body.event_id not in service.samples:
            raise HTTPException(404, 'No such sample.')
        job_id = await run_in_threadpool(create_run, body.event_id, service.samples[body.event_id], str(me['id']))
        try:
            await service.queue(job_id)
        except Exception as e:
            log_error('A run could not be queued', e)
            await run_in_threadpool(fail, job_id)
            raise HTTPException(503, store.NOT_STARTED) from None
        return {'id': job_id}

    @app.get('/api/runs/{job_id}')
    def get_run(job_id: UUID) -> dict:
        return run_json(find_run(job_id))

    @app.get('/api/runs/{job_id}/pages/{number}.png')
    async def page_image(job_id: UUID, number: int) -> Response:
        return await png(find_run, job_id, number, drawing)

    @app.post('/api/chat', dependencies=[Depends(not_paused)])
    async def chat(body: ChatRequest, me: Me) -> dict:
        visitor = str(me['id'])
        if body.chat_id is None:
            return await service.answer(body, visitor)
        question = visitor, body.chat_id
        if question in service.answering:  # both answers would continue the same history
            raise HTTPException(409, 'Your last question in this chat is still being answered. Wait for it.')
        service.answering.add(question)
        try:
            return await service.answer(body, visitor)
        finally:
            service.answering.discard(question)

    @app.post('/internal/work', dependencies=[Depends(from_tasks)])
    async def do_work(body: WorkRequest) -> dict:
        """An error here is a 5xx, and Cloud Tasks calls again: Temporal or the database couldn't be reached."""
        if await run_in_threadpool(can_work, body.job_id):
            await service.work(body.job_id)
        return {'status': 'ended'}


def create_app(settings: Settings, ehr: Ehr, model: Model | str | None = None,
               supabase: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """`model` and `supabase` are for tests, which script them."""
    service = Service(settings, ehr, model or settings.model)
    staff = Staff(settings.supabase_url, settings.supabase_key, database, supabase)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        to_thread.current_default_thread_limiter().total_tokens = THREADS
        yield
        await service.stop()
        await staff.close()

    # Without its schema there are no docs pages. FastAPI traces each request, without its headers, body or address; its
    # logs would add an error's message.
    app = FastAPI(title='Intake', openapi_url=None, lifespan=lifespan, max_body_size=MAX_BODY,
                  dependencies=[Depends(staff)], telemetry={'logs': False, 'operation_spans': False})
    app.state.service, app.state.staff = service, staff
    drawing = CapacityLimiter(DRAWING)
    add_error_handlers(app)
    add_routes(app, service, staff, drawing)
    add_referral_routes(app, staff, drawing)
    add_queue_routes(app, staff, database, drawing)
    app.add_middleware(PlainErrors)
    app.add_middleware(Doorstep, secret=settings.work_secret)
    # Last, so it is the outermost, and the page can read an error too.
    app.add_middleware(CORSMiddleware, allow_origins=[settings.allowed_origin], allow_methods=['GET', 'POST'],
                       allow_headers=['Authorization', 'Content-Type'])
    # Not add_middleware: FastAPI refuses a large body outside of those, and that answer needs the header too.
    build = app.build_middleware_stack
    app.build_middleware_stack = lambda: NoStore(build())
    return app


def main() -> int:
    os.environ.update(cleaned(os.environ))
    try:
        settings, ehr = load(), Medplum.from_env()
    except (SettingsError, RuntimeError) as e:  # both name variables only
        print(e, file=sys.stderr)
        return 1
    logfire.configure(send_to_logfire='if-token-present', service_name='intake-public', console=False,
                      distributed_tracing=False)  # a request must not say which trace it belongs to
    logfire.instrument_pydantic_ai()
    logfire.instrument_httpx()
    logging.basicConfig(level=logging.WARNING, handlers=[logging.StreamHandler(), logfire.LogfireLoggingHandler()])
    uvicorn.run(create_app(settings, ehr), host=os.environ.get('HOST', '127.0.0.1'),
                port=int(os.environ.get('PORT', '8080')), access_log=False, proxy_headers=False, server_header=False,
                log_level='warning', timeout_graceful_shutdown=SHUTDOWN_S)
    return 0


if __name__ == '__main__':
    sys.exit(main())
