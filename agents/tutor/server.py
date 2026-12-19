"""The study agent over HTTP: the tutor-turn Edge Function forwards each chat message here with a shared secret.

Run with `python -m agents tutor serve`. Env: DATABASE_URL, TUTOR_SECRET, TUTOR_CHAT_MODEL and the model's key.
"""

import hmac
import logging
import os
import random
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import FastAPI, Header
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from agents.tutor import db
from agents.tutor.agent import Deps, study_agent, turn_failed

NO_SECRET = "TUTOR_SECRET is not set: the server needs the secret the Edge Function sends as X-Tutor-Secret"
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not os.environ.get("TUTOR_SECRET"):
        raise RuntimeError(NO_SECRET)
    yield


app = FastAPI(lifespan=lifespan)


class TurnIn(BaseModel):
    user_id: UUID
    chat_id: UUID
    text: str = Field(min_length=1, max_length=4000)


def _error(status: int, msg: str) -> JSONResponse:
    return JSONResponse({"error": msg}, status_code=status)


@app.get("/health")
def health() -> dict:
    return {"ok": True}


@app.post("/turn")
async def turn(body: TurnIn, x_tutor_secret: str = Header("")):
    if not hmac.compare_digest(x_tutor_secret.encode(), os.environ["TUTOR_SECRET"].encode()):
        return _error(401, "bad or missing X-Tutor-Secret")
    # The agent runs on this event loop (its cached model client is bound to one loop); blocking DB calls that can
    # wait go to the threadpool, so a turn waiting on another turn's row lock doesn't stall the loop.
    try:
        with await run_in_threadpool(db.connect) as conn, conn.transaction():  # lock held from load to save
            chat = await run_in_threadpool(db.load_chat, conn, body.chat_id, body.user_id)
            if chat is None:
                return _error(404, "no such chat")
            deps = Deps(conn, random.Random(), chat.project_id, body.user_id, chat.id)
            result = await study_agent().run(body.text, deps=deps, message_history=chat.history)
            db.save_history(conn, chat.id, result.all_messages())
    except Exception as e:  # the transaction rolled back: history and grades as before the turn
        log.exception("turn failed for chat %s", body.chat_id)
        return _error(502, turn_failed(e))
    return {"reply": result.output, "chat_id": str(chat.id)}
