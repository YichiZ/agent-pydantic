"""One plain answer for each kind of error, and a log line with its type only: an error's message can hold a page's
text, or the database's address."""

import asyncio
import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agents.intake import jobs
from agents.intake.chat import MAX_QUESTION
from agents.intake.hosted import reviews, store
from agents.intake.server import error

NO_RUN = 'No such run.'
NO_REFERRAL = 'No such referral.'
NOT_QUEUED = 'This referral is not in the queue.'
MAX_NOTE = 1000  # characters
BAD_NOTE = f'Write a note of 1 to {MAX_NOTE} characters.'
BAD_AGENT = 'Say whether the agent was right.'
BAD_QUESTION = f'Ask a question of 1 to {MAX_QUESTION} characters.'
# The first of these that is wrong is what the page shows.
BAD_FIELDS = {'note': BAD_NOTE, 'agent': BAD_AGENT, 'agent_wrong': reviews.BAD_WRONG, 'follow_up_on': reviews.BAD_DATE,
              'question': BAD_QUESTION}
UNKNOWN = {'/api/queue/': NOT_QUEUED, '/api/referrals/': NO_REFERRAL}  # and for any other address, NO_RUN
BODY_S = 10  # for a request's whole body to arrive. The largest is 10 kB.
log = logging.getLogger('intake')


def log_error(what: str, e: BaseException) -> None:
    log.error('%s: %s', what, type(e).__name__)


def _in_time(receive: Receive) -> Receive:
    """`receive`, refusing a body that takes too long: each request holds one of the server's 80 places. Once the body
    is there nothing is cut: the next message is the caller leaving, however long the answer takes."""
    deadline, arrived = None, False

    async def timed() -> Message:
        nonlocal deadline, arrived
        if arrived:
            return await receive()
        deadline = deadline or asyncio.get_running_loop().time() + BODY_S
        try:
            async with asyncio.timeout_at(deadline):
                message = await receive()
        except TimeoutError:
            raise HTTPException(408, 'The request did not arrive in time.', {'Connection': 'close'}) from None
        arrived = not message.get('more_body', False)
        return message

    return timed


class PlainErrors:
    """Answers an error nobody expected. Starlette's own handler for those is outside the CORS headers, so the page
    couldn't read its answer, and it passes the error on to Uvicorn, which logs the message. Also drops a request whose
    body doesn't arrive."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        started = False

        async def watched(message: Message) -> None:
            nonlocal started
            started = started or message['type'] == 'http.response.start'
            await send(message)

        try:
            await self.app(scope, _in_time(receive), watched)
        except Exception as e:
            if started or scope['type'] != 'http':
                raise  # such as FastAPI's own signal that it has refused a large body
            log_error('A request failed', e)
            await error(500, 'Something went wrong. Try again.')(scope, receive, send)


class NoStore:
    """Tells the browser to keep no copy of any answer, so none is left after signing out."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def marked(message: Message) -> None:
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message)['Cache-Control'] = 'private, no-store'
            await send(message)

        await self.app(scope, receive, marked)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def refused(_request: Request, e: HTTPException) -> JSONResponse:
        response = error(e.status_code, e.detail)
        response.headers.update(e.headers or {})
        return response

    @app.exception_handler(store.LimitReached)
    async def limited(_request: Request, e: store.LimitReached) -> JSONResponse:
        return error(429, str(e))

    @app.exception_handler(jobs.Unavailable)
    async def unavailable(_request: Request, e: jobs.Unavailable) -> JSONResponse:
        log.error('No database: %s', e)
        return error(503, "The referral database can't be reached. Try again.")

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, e: RequestValidationError) -> JSONResponse:
        places = {str(part) for problem in e.errors() for part in problem['loc']}
        if 'path' in places:
            return error(404, next((message for root, message in UNKNOWN.items()
                                    if request.url.path.startswith(root)), NO_RUN))
        for name, message in BAD_FIELDS.items():
            if name in places:
                return error(422, message)
        return error(422, 'The request is not valid.')
