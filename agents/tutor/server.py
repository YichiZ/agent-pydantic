"""The study agent over HTTP: the tutor-turn Edge Function forwards each chat message here with a shared secret.

Run with `python -m agents tutor serve`. Env: TUTOR_SECRET, TUTOR_CHAT_MODEL and the model's key, plus either
SUPABASE_URL, SUPABASE_ANON_KEY and TUTOR_AGENT_TOKEN (Supabase's REST API; what the Daytona sandbox uses) or
DATABASE_URL; optional TUTOR_DAILY_LIMIT (answered turns per UTC day for the whole site, default 1000).
"""

import asyncio
import hmac
import logging
import os
import random
from contextlib import asynccontextmanager
from uuid import UUID

import httpx
import openai
import psycopg
from fastapi import FastAPI, Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from pydantic_ai.exceptions import ModelAPIError, UserError

from agents.tutor import db, store as stores
from agents.tutor.agent import Deps, study_agent

NO_SECRET = "TUTOR_SECRET is not set: the server needs the secret the Edge Function sends as X-Tutor-Secret"
NO_DB = "the tutor can't reach its database; try again"  # fixed: connect errors name the host and user
NO_MODEL = "the tutor's model is unavailable; try again"  # fixed: auth errors can echo part of the key
TURN_FAILED = "that turn failed; ask again"  # fixed: the detail goes to the log, not the browser
TOO_SLOW = "the tutor took too long, so nothing was saved; ask again"
BUSY = "this chat is still answering; try again in a moment"
LIMIT_REACHED = "the tutor has reached today's limit for everyone; it resets at midnight UTC"
DAILY_LIMIT = int(os.environ.get("TUTOR_DAILY_LIMIT", "1000"))  # every turn bills the owner's model key
TURN_TIMEOUT_S = 120  # under the Edge Function's ~150 s wall clock, so the browser gets our error, not the platform's
REST_ENV = ("SUPABASE_URL", "SUPABASE_ANON_KEY")  # with TUTOR_AGENT_TOKEN: data through Supabase's REST API
DATA_ERRORS = (db.MissingDatabaseURL, psycopg.Error, stores.DataError)
MODEL_ERRORS = (ModelAPIError, UserError, openai.OpenAIError, httpx.HTTPError)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not os.environ.get("TUTOR_SECRET"):
        raise RuntimeError(NO_SECRET)
    if os.environ.get("TUTOR_AGENT_TOKEN") and (missing := [n for n in REST_ENV if not os.environ.get(n)]):
        raise RuntimeError(f"TUTOR_AGENT_TOKEN is set but {', '.join(missing)} is not: the REST API needs both")
    yield


app = FastAPI(lifespan=lifespan)


class TurnIn(BaseModel):
    user_id: UUID
    chat_id: UUID
    text: str = Field(min_length=1, max_length=4000)


def _error(status: int, msg: str) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


@app.exception_handler(RequestValidationError)
async def bad_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    fields = sorted({str(e["loc"][-1]) for e in exc.errors()})  # names only: never echo the input
    return _error(422, f"bad request: invalid {', '.join(fields)}")


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/turn")
async def turn(body: TurnIn, x_tutor_secret: str = Header("")):
    if not hmac.compare_digest(x_tutor_secret.encode(), os.environ["TUTOR_SECRET"].encode()):
        return _error(401, "bad or missing X-Tutor-Secret")
    # The agent runs on this event loop (its cached model client is bound to one loop); blocking store calls the
    # server makes itself go to the threadpool.
    try:
        store = await run_in_threadpool(open_store)
    except DATA_ERRORS:
        log.exception("cannot reach the database")
        return _error(502, NO_DB)
    try:
        try:
            used = await run_in_threadpool(store.bump_turns, 1)  # own committed statement: no shared lock held
        except DATA_ERRORS:
            log.exception("cannot count the turn")
            return _error(502, NO_DB)
        answered = False
        try:
            if used > DAILY_LIMIT:
                return _error(429, LIMIT_REACHED)
            out = await _answer(store, body)
            answered = not isinstance(out, JSONResponse)
            return out
        finally:
            if not answered:  # only answered turns count
                try:
                    await run_in_threadpool(store.bump_turns, -1)
                except DATA_ERRORS:
                    log.exception("cannot take back the count of an unanswered turn")
    finally:
        store.close()


def open_store() -> stores.Store:
    """Supabase's REST API as tutor_agent when TUTOR_AGENT_TOKEN is set (the Daytona sandbox reaches only port 443),
    else a direct connection. The direct one raises MissingDatabaseURL or a psycopg error."""
    if token := os.environ.get("TUTOR_AGENT_TOKEN"):
        return stores.rest(os.environ["SUPABASE_URL"], os.environ["SUPABASE_ANON_KEY"], token)
    return stores.local(db.connect())


async def _answer(store: stores.Store, body: TurnIn) -> dict | JSONResponse:
    try:
        chat = await run_in_threadpool(store.load_chat, body.chat_id, body.user_id)
        if chat is None:
            return _error(404, "no such chat")
        deps = Deps(store, random.Random(), chat.project_id, body.user_id, chat.id)
        async with asyncio.timeout(TURN_TIMEOUT_S):
            result = await study_agent().run(body.text, deps=deps, message_history=chat.history)
        # Optimistic: saved only if no other turn saved since load_chat. all_messages() is trimmed, so append.
        # ponytail: quiz grades recorded during a turn that then loses this race (or fails) stay recorded; a
        # transaction across the model call would need a held connection, which the REST store can't do.
        saved = await run_in_threadpool(store.append_history, chat.id, body.user_id, len(chat.history),
                                        result.new_messages())
    except Exception as e:
        log.exception("turn failed for chat %s", body.chat_id)
        if isinstance(e, TimeoutError):
            return _error(504, TOO_SLOW)
        if isinstance(e, DATA_ERRORS):
            return _error(502, NO_DB)
        if isinstance(e, MODEL_ERRORS):
            return _error(502, NO_MODEL)
        return _error(502, TURN_FAILED)
    if not saved:
        return _error(409, BUSY)
    return {"reply": result.output, "chat_id": str(chat.id)}
