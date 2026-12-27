"""The study agent over HTTP: the tutor-turn Edge Function forwards each chat message here with a shared secret.

Run with `python -m agents tutor serve`. Env: TUTOR_SECRET, TUTOR_CHAT_MODEL and the model's key, plus either
SUPABASE_URL, SUPABASE_ANON_KEY and TUTOR_AGENT_TOKEN (Supabase's REST API; what the Daytona sandbox uses) or
DATABASE_URL; optional TUTOR_DAILY_LIMIT (answered turns per UTC day for the whole site, default 1000);
optional LOGFIRE_TOKEN and LOGFIRE_RELAY_URL for tracing (see trace_to_logfire).
"""

import asyncio
import hmac
import importlib.util
import logging
import os
import random
import time
from contextlib import asynccontextmanager
from typing import Any, Literal
from uuid import UUID

import httpx
import logfire
import openai
import psycopg
from fastapi import BackgroundTasks, FastAPI, Header, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic import BaseModel, Field, model_validator
from pydantic_ai.exceptions import ModelAPIError, UserError
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, UserPromptPart

from agents.tutor import db, indexing, learn
from agents.tutor import store as stores
from agents.tutor.agent import Deps, split_suggestions, study_agent, without_suggestions
from agents.tutor.learn_agent import BUTTON_TEXT as LEARN_BUTTON_TEXT
from agents.tutor.learn_agent import LearnDeps, learn_agent, now_utc
from agents.tutor.learn_review import write_review

NO_SECRET = "TUTOR_SECRET is not set: the server needs the secret the Edge Function sends as X-Tutor-Secret"
NO_DB = "the tutor can't reach its database; try again"  # fixed: connect errors name the host and user
NO_MODEL = "the tutor's model is unavailable; try again"  # fixed: auth errors can echo part of the key
TURN_FAILED = "that turn failed; ask again"  # fixed: the detail goes to the log, not the browser
TOO_SLOW = "the tutor took too long, so nothing was saved; ask again"
BUSY = "this chat is still answering; try again in a moment"
LIMIT_REACHED = "the tutor has reached today's limit for everyone; it resets at midnight UTC"
NO_QUESTION = "no quiz question is open"
HINT_USED = "hint already used for this question"
# Buttons are ids: the server writes the user's text, so a typed message can never pass as a free button.
BUTTON_TEXT = {"idk": "I don't know.", "hint": "Give me a hint.", "end_quiz": "End quiz."}
QUIZ_ENDED = "Quiz ended. Ask anything, or start another quiz."
FREE_BUTTONS = ("idk", "hint", "end_quiz", "start_over", learn.REVIEWED)  # don't use a monthly message (§4.5.1)
LEARN_ONLY = "that button is only for Learn sessions"
DAILY_LIMIT = int(os.environ.get("TUTOR_DAILY_LIMIT", "1000"))  # every turn bills the owner's model key
TURN_TIMEOUT_S = 100  # plus ~4 data calls (10 s per httpx phase): under the Edge Function's ~150 s wall clock
REST_ENV = ("SUPABASE_URL", "SUPABASE_ANON_KEY")  # with TUTOR_AGENT_TOKEN: data through Supabase's REST API
DATA_ERRORS = (db.MissingDatabaseURL, psycopg.Error, stores.DataError)
MODEL_ERRORS = (ModelAPIError, UserError, openai.OpenAIError, httpx.HTTPError)
log = logging.getLogger(__name__)


def trace_to_logfire(fastapi_app: FastAPI | None = None) -> None:
    """Send every run (model requests, tool calls and results) to Logfire. In the Daytona sandbox, which can't reach
    Logfire, spans go through the otel-relay Edge Function: set LOGFIRE_RELAY_URL (…/functions/v1/otel-relay) and
    LOGFIRE_TOKEN. Locally, LOGFIRE_TOKEN or .logfire/ alone sends straight to Logfire. Without either this sends and
    prints nothing."""
    relay, token = os.environ.get("LOGFIRE_RELAY_URL"), os.environ.get("LOGFIRE_TOKEN")
    if relay and token:
        # Not base_url: logfire joins '/v1/traces' onto it as an absolute path, which drops the relay's path.
        exporter = OTLPSpanExporter(endpoint=f"{relay.rstrip('/')}/v1/traces", headers={"Authorization": token})
        logfire.configure(send_to_logfire=False, service_name="tutor", console=False,
                          additional_span_processors=[BatchSpanProcessor(exporter)])
    else:
        logfire.configure(send_to_logfire="if-token-present", service_name="tutor", console=False)
    logfire.instrument_pydantic_ai()
    if fastapi_app is not None and importlib.util.find_spec("opentelemetry.instrumentation.fastapi"):
        logfire.instrument_fastapi(fastapi_app)


@asynccontextmanager
async def lifespan(app_: FastAPI):
    if not os.environ.get("TUTOR_SECRET"):
        raise RuntimeError(NO_SECRET)
    if os.environ.get("TUTOR_AGENT_TOKEN") and (missing := [n for n in REST_ENV if not os.environ.get(n)]):
        raise RuntimeError(f"TUTOR_AGENT_TOKEN is set but {', '.join(missing)} is not: the REST API needs both")
    trace_to_logfire(app_)
    yield


app = FastAPI(lifespan=lifespan)


class TurnIn(BaseModel):
    """Exactly one of text and button; a button's via is "button" (the default when a button is sent)."""
    user_id: UUID
    chat_id: UUID
    text: str | None = Field(None, max_length=4000, pattern=r"\S")  # not blank
    via: Literal["typed", "starter", "chip", "button"] | None = None
    button: Literal["idk", "hint", "end_quiz", "just_tell_me", "harder", "easier", "review", "start_over",
                    "round_review"] | None = None

    @model_validator(mode="after")
    def text_xor_button(self) -> "TurnIn":
        if (self.text is None) == (self.button is None):
            raise ValueError("send text or a button")
        if (self.via == "button") != (self.button is not None) and self.via is not None:
            raise ValueError("via is 'button' exactly when a button is sent")
        return self.model_copy(update={"via": self.via or ("button" if self.button else "typed")})

    @property
    def prompt(self) -> str:
        return self.text if self.button is None else {**LEARN_BUTTON_TEXT, **BUTTON_TEXT}.get(self.button, "")


def _error(status: int, msg: str) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


@app.exception_handler(RequestValidationError)
async def bad_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
    """The Edge Function forwards the browser's body unchecked, so this is where it is validated."""
    fields = sorted({str(e["loc"][-1]) for e in exc.errors()})  # names only: never echo the input
    return _error(400, f"bad request: invalid {', '.join(fields)}")


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/turn")
async def turn(body: TurnIn, background: BackgroundTasks, x_tutor_secret: str = Header("")):
    if not hmac.compare_digest(x_tutor_secret.encode(), os.environ["TUTOR_SECRET"].encode()):
        return _error(401, "bad or missing X-Tutor-Secret")
    # The agent runs on this event loop (its cached model client is bound to one loop); blocking store calls go to
    # the threadpool.
    try:
        store = await run_in_threadpool(open_store)
    except DATA_ERRORS:
        log.exception("cannot reach the database")
        return _error(502, NO_DB)
    try:
        out = await _claimed_turn(store, body, background)
    except BaseException:
        store.close()
        raise
    background.add_task(store.close)  # after finish_turn, which runs once the response is sent
    return out


def open_store() -> stores.Store:
    """Supabase's REST API as tutor_agent when TUTOR_AGENT_TOKEN is set (the Daytona sandbox reaches only port 443),
    else a direct connection. The direct one raises MissingDatabaseURL or a psycopg error."""
    if token := os.environ.get("TUTOR_AGENT_TOKEN"):
        return stores.rest(os.environ["SUPABASE_URL"], os.environ["SUPABASE_ANON_KEY"], token)
    return stores.local(db.connect())


async def _claimed_turn(store: stores.Store, body: TurnIn, background: BackgroundTasks) -> dict | JSONResponse:
    """Claim the chat (a busy one is refused before any cost), check a button, count the turn, answer, save or let go.

    A typed, starter or chip turn first takes one of the user's monthly messages (refused with 429 at the limit). A turn
    refused before the model is settled as 'limit' and not counted; once the model ran, the turn cost money and
    stays counted (ok or failed), so failing or racing turns can't get around the daily cap. finish_turn runs after the
    response, so the Edge Function's clock covers only claim, begin_turn, save and release.
    """
    try:
        claim = await run_in_threadpool(store.claim_chat, body.chat_id, body.user_id)
    except DATA_ERRORS:
        log.exception("cannot claim chat %s", body.chat_id)
        return _error(502, NO_DB)
    if claim is None:
        return _error(404, "no such chat")
    if claim == stores.BUSY:
        return _error(409, BUSY)
    saved = False
    try:
        session = None  # a Learn chat's chapter and state
        if claim.chat.kind == "learn":
            try:
                session = await run_in_threadpool(store.learn_context, claim.chat.id, body.user_id)
            except DATA_ERRORS:
                log.exception("cannot load the Learn session of chat %s", body.chat_id)
                return _error(502, NO_DB)
            if session is None:
                return _error(404, "no such chat")
            refused = learn.refusal(session.state, body.button)
        else:
            refused = button_refusal(body.button, claim.chat.turn_state)
        if refused:
            return _error(409, refused)
        if body.button == "end_quiz":
            out, saved = await _end_quiz(store, body, claim.chat, background)
            return out
        if body.button == "start_over":
            out, saved = await _start_over(store, body, claim.chat, session, background)
            return out
        try:  # the free buttons (idk, hint) don't use the monthly allowance
            begun = await run_in_threadpool(store.begin_turn, body.user_id, body.chat_id,
                                            {"via": body.via, "button": body.button}, body.button not in FREE_BUTTONS)
        except DATA_ERRORS:
            log.exception("cannot count the turn")
            return _error(502, NO_DB)
        if isinstance(begun, dict):  # no messages left this month: the one 429 shape (§4.5.1)
            return JSONResponse(begun, status_code=429)
        turn_id, used = begun
        if used > DAILY_LIMIT:
            background.add_task(_settle, store, turn_id, "limit", {})
            return _error(429, LIMIT_REACHED)
        started = time.monotonic()
        if body.button == learn.REVIEWED:
            out, saved, meta = await _round_review(store, body, claim.chat, session)
        else:
            out, saved, meta = await (_learn_answer(store, body, claim.chat, session) if session
                                      else _answer(store, body, claim.chat))
        meta = {**meta, "latency_ms": round((time.monotonic() - started) * 1000)}
        background.add_task(_settle, store, turn_id, "ok" if saved else "failed", meta)
        return out
    finally:
        if not saved:  # a saved turn let go of the chat already; the 150 s expiry covers a crash here
            await _quietly(store.release_chat, claim)


def button_refusal(button: str | None, state: dict[str, Any]) -> str | None:
    """Why a quiz button can't be used now in a plain chat, or None: only while a question is open, Hint once per
    question; the Learn buttons never."""
    if button is None:
        return None
    if button not in BUTTON_TEXT:
        return LEARN_ONLY
    if state.get("mode") != "quiz_question":
        return NO_QUESTION
    if button == "hint" and state.get("hint_used"):
        return HINT_USED
    return None


def shown_rows(messages: list[ModelMessage]) -> int:
    """How many rows the chat_messages view makes of these messages: text user prompts and text replies."""
    return sum(isinstance(p, TextPart) or (isinstance(p, UserPromptPart) and isinstance(p.content, str))
               for m in messages for p in m.parts)


def next_state(prev: dict[str, Any], deps: Deps, button: str | None, suggestions: list[str],
               rows: int) -> dict[str, Any]:
    """The chat's turn_state after a model turn, from the quiz tools that succeeded (§5.8), never the reply text.
    `rows`: the chat's chat_messages rows after this turn; a new question's is the last (`question_ord`), so the
    browser marks it, not a later follow-up or hint, while it stays open."""
    if deps.quiz == "started":
        return {"mode": "quiz_question", "suggestions": [], "quiz_section": deps.quiz_section, "hint_used": False,
                "question_ord": rows}
    if deps.quiz == "graded":
        return {"mode": "quiz_grade", "suggestions": suggestions, "quiz_section": None, "hint_used": False}
    if prev.get("mode") == "quiz_question":  # a follow-up or Hint: the question stays open, without chips
        return {**prev, "suggestions": [], "hint_used": bool(prev.get("hint_used")) or button == "hint"}
    return {"mode": "answer", "suggestions": suggestions, "quiz_section": None, "hint_used": False}


def _response(reply: str, chat: stores.Chat, state: dict[str, Any]) -> dict:
    return {"reply": reply, "chat_id": str(chat.id), "mode": state["mode"], "suggestions": state["suggestions"],
            "quiz_section": state["quiz_section"]}


async def _end_quiz(store: stores.Store, body: TurnIn, chat: stores.Chat,
                    background: BackgroundTasks) -> tuple[dict | JSONResponse, bool]:
    """Closes the quiz with a fixed reply and no model call; logged, but not counted. (response, saved)."""
    state = {"mode": "answer", "suggestions": [], "quiz_section": None, "hint_used": False}
    messages = [ModelRequest(parts=[UserPromptPart(body.prompt)]), ModelResponse(parts=[TextPart(QUIZ_ENDED)])]
    try:
        saved = await run_in_threadpool(store.append_history, chat.id, body.user_id, len(chat.history), messages,
                                        state)
    except DATA_ERRORS:
        log.exception("cannot end the quiz in chat %s", chat.id)
        return _error(502, NO_DB), False
    if not saved:
        return _error(409, BUSY), False
    background.add_task(_log_end_quiz, store, body)
    return _response(QUIZ_ENDED, chat, state), True


def _log_end_quiz(store: stores.Store, body: TurnIn, mode: str = "answer") -> None:
    try:
        turn_id, _ = store.begin_turn(body.user_id, body.chat_id, {"via": body.via, "button": body.button})
    except DATA_ERRORS:
        log.exception("cannot log the button %s", body.button)
        return
    _settle(store, turn_id, "ok", {"mode": mode})


LEARN_STATE = {"mode": "learn", "suggestions": [], "quiz_section": None}


def _learn_response(reply: str, chat: stores.Chat, state: learn.State, has_messages: bool) -> dict:
    return {"reply": reply, "chat_id": str(chat.id), "mode": "learn", "suggestions": [], "quiz_section": None,
            "learn": learn.view(state, has_messages)}


async def _start_over(store: stores.Store, body: TurnIn, chat: stores.Chat, session: stores.LearnContext | None,
                      background: BackgroundTasks) -> tuple[dict | JSONResponse, bool]:
    """Wipes a Learn session (conversation and skill map; same chapter and goal) with no model call; logged, not
    counted. (response, saved)."""
    if session is None:
        return _error(409, LEARN_ONLY), False
    fresh = learn.restart(session.state)
    try:
        saved = await run_in_threadpool(store.restart_learn, chat.id, body.user_id, fresh)
    except DATA_ERRORS:
        log.exception("cannot start over in chat %s", chat.id)
        return _error(502, NO_DB), False
    if not saved:
        return _error(409, BUSY), False
    background.add_task(_log_end_quiz, store, body, "learn")
    return _learn_response("", chat, fresh, False), True


def _settle(store: stores.Store, turn_id: int, outcome: str, meta: dict[str, Any]) -> None:
    """finish_turn, logged on failure: the turn stays pending, which still counts against the cap."""
    try:
        store.finish_turn(turn_id, outcome, meta)
    except DATA_ERRORS:
        log.exception("cannot settle turn %s", turn_id)


async def _quietly(fn, *args) -> None:
    try:
        await run_in_threadpool(fn, *args)
    except DATA_ERRORS:
        log.exception("%s failed", getattr(fn, "__name__", fn))


def _turn_error(e: Exception) -> JSONResponse:
    if isinstance(e, TimeoutError):
        return _error(504, TOO_SLOW)
    if isinstance(e, DATA_ERRORS):
        return _error(502, NO_DB)
    if isinstance(e, MODEL_ERRORS):
        return _error(502, NO_MODEL)
    return _error(502, TURN_FAILED)


async def _answer(store: stores.Store, body: TurnIn,
                  chat: stores.Chat) -> tuple[dict | JSONResponse, bool, dict[str, Any]]:
    """(response, saved, activity meta: mode and tokens once the model answered)."""
    deps = Deps(store, random.Random(), chat.project_id, body.user_id, chat.id)
    meta: dict[str, Any] = {}
    try:
        async with asyncio.timeout(TURN_TIMEOUT_S):
            result = await study_agent().run(body.prompt, deps=deps, message_history=chat.history)
        meta = {"input_tokens": result.usage.input_tokens, "output_tokens": result.usage.output_tokens}
        # The suggestions block is cut from the saved reply; while a question is open its suggestions are dropped.
        messages, suggestions = without_suggestions(result.new_messages())
        state = next_state(chat.turn_state, deps, body.button, suggestions, shown_rows(chat.history + messages))
        meta = {**meta, "mode": state["mode"]}
        # all_messages() is trimmed, so append. The length check is a second guard behind the claim: a turn whose
        # claim lapsed can't save over a newer one.
        # ponytail: quiz grades recorded during a turn that then fails stay recorded; a transaction across the
        # model call would need a held connection, which the REST store can't do.
        saved = await run_in_threadpool(store.append_history, chat.id, body.user_id, len(chat.history), messages,
                                        state)
    except Exception as e:
        log.exception("turn failed for chat %s", body.chat_id)
        return _turn_error(e), False, meta
    if not saved:
        return _error(409, BUSY), False, meta
    return _response(split_suggestions(result.output)[0], chat, state), True, meta


@app.post("/index", status_code=202)
async def index(body: indexing.IndexIn, background: BackgroundTasks, x_tutor_secret: str = Header("")):
    """Indexes the user's uploaded files and links after answering (§5.1, §5.3): the tutor-index Edge Function sends
    signed URLs and real sizes, never a Storage key, and each link's page, which it fetched (this server never goes
    to the open web). 202 {"accepted": [ids]}; the Knowledge Base polls the sources' status."""
    if not hmac.compare_digest(x_tutor_secret.encode(), os.environ["TUTOR_SECRET"].encode()):
        return _error(401, "bad or missing X-Tutor-Secret")
    try:
        store = await run_in_threadpool(open_store)
    except DATA_ERRORS:
        log.exception("cannot reach the database")
        return _error(502, NO_DB)
    background.add_task(indexing.index_sources, store, body)  # closes the store
    return {"accepted": [str(s.id) for s in body.sources]}

async def _learn_answer(store: stores.Store, body: TurnIn, chat: stores.Chat,
                        session: stores.LearnContext) -> tuple[dict | JSONResponse, bool, dict[str, Any]]:
    """A Learn turn (§5.9): the Learn agent's tools change the session state through learn.py; it is saved with the
    turn, so a failed turn changes nothing. (response, saved, activity meta)."""
    now = now_utc()
    state = learn.start_turn(session.state, body.button, now)
    deps = LearnDeps(store, chat.project_id, body.user_id, chat.id, session, state,
                     learn.resume_note(session.state, now))
    meta: dict[str, Any] = {}
    try:
        async with asyncio.timeout(TURN_TIMEOUT_S):
            result = await learn_agent().run(body.prompt, deps=deps, message_history=chat.history)
        meta = {"input_tokens": result.usage.input_tokens, "output_tokens": result.usage.output_tokens}
        state = learn.end_turn(deps.state, result.output, body.button)
        meta = {**meta, "mode": "learn", "phase": state["phase"]}
        saved = await run_in_threadpool(store.save_learn_turn, chat.id, body.user_id, len(chat.history),
                                        result.new_messages(), {**LEARN_STATE, "hint_used": state["hint_used"]},
                                        state)
    except Exception as e:
        log.exception("Learn turn failed for chat %s", body.chat_id)
        return _turn_error(e), False, meta
    if not saved:
        return _error(409, BUSY), False, meta
    return _learn_response(result.output, chat, state, True), True, meta


async def _round_review(store: stores.Store, body: TurnIn, chat: stores.Chat,
                        session: stores.LearnContext) -> tuple[dict | JSONResponse, bool, dict[str, Any]]:
    """Writes the review of the round just finished into the session; the conversation is left as it is."""
    meta: dict[str, Any] = {"mode": "learn"}
    deps = LearnDeps(store, chat.project_id, body.user_id, chat.id, session, session.state)
    try:
        async with asyncio.timeout(TURN_TIMEOUT_S):
            state, tokens = await write_review(deps, chat.history)
        meta = {**meta, **tokens}
        saved = await run_in_threadpool(store.save_learn_turn, chat.id, body.user_id, len(chat.history), [],
                                        chat.turn_state, state)
    except Exception as e:
        log.exception("round review failed for chat %s", body.chat_id)
        return _turn_error(e), False, meta
    if not saved:
        return _error(409, BUSY), False, meta
    return _learn_response("", chat, state, True), True, meta
