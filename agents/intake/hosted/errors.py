"""One plain answer for each kind of error, and a log line with its type only: an error's message can hold a page's
text, or the database's address."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agents.intake import jobs
from agents.intake.chat import MAX_QUESTION
from agents.intake.hosted import store
from agents.intake.server import error

NO_RUN = 'No such run.'
BAD_QUESTION = f'Ask a question of 1 to {MAX_QUESTION} characters.'
log = logging.getLogger('intake')


def log_error(what: str, e: BaseException) -> None:
    log.error('%s: %s', what, type(e).__name__)


class PlainErrors:
    """Answers an error nobody expected. Starlette's own handler for those is outside the CORS headers, so the page
    couldn't read its answer, and it passes the error on to Uvicorn, which logs the message."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        started = False

        async def watched(message: Message) -> None:
            nonlocal started
            started = started or message['type'] == 'http.response.start'
            await send(message)

        try:
            await self.app(scope, receive, watched)
        except Exception as e:
            if started or scope['type'] != 'http':
                raise  # such as FastAPI's own signal that it has refused a large body
            log_error('A request failed', e)
            await error(500, 'Something went wrong. Try again.')(scope, receive, send)


def add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(HTTPException)
    async def refused(_request: Request, e: HTTPException) -> JSONResponse:
        return error(e.status_code, e.detail)

    @app.exception_handler(store.LimitReached)
    async def limited(_request: Request, e: store.LimitReached) -> JSONResponse:
        return error(429, str(e))

    @app.exception_handler(jobs.Unavailable)
    async def unavailable(_request: Request, e: jobs.Unavailable) -> JSONResponse:
        log.error('No database: %s', e)
        return error(503, "The referral database can't be reached. Try again.")

    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, e: RequestValidationError) -> JSONResponse:
        places = {str(part) for problem in e.errors() for part in problem['loc']}
        if 'path' in places:
            return error(404, NO_RUN)
        return error(422, BAD_QUESTION if 'question' in places else 'The request is not valid.')
