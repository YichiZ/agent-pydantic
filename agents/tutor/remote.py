"""The store over HTTPS: the deployed server's reads and writes go to the tutor-data Edge Function
(supabase/functions/_shared/data.ts), because Daytona Tier 1/2 sandboxes reach only port 443, not Postgres.

Same op names, arguments and return types as db.Local (db.STORE_OPS), so the agent tools don't fork.
"""

import uuid
from typing import Any

import httpx
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter

from agents.tutor.db import LAST_N, Chat, ChunkRow, Hit, Section

TIMEOUT_S = 10


class DataError(RuntimeError):
    """tutor-data was unreachable, slow or refused; the message names the op and status, never the response."""


def _jsonable(v: Any) -> Any:
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v


def _uuid(v: str | None) -> uuid.UUID | None:
    return None if v is None else uuid.UUID(v)


class Remote:
    def __init__(self, url: str, secret: str, transport: httpx.BaseTransport | None = None):
        self.url = url
        self._http = httpx.Client(timeout=TIMEOUT_S, headers={"x-tutor-secret": secret}, transport=transport)

    def _call(self, op: str, **args: Any) -> Any:
        try:
            r = self._http.post(self.url, json={"op": op, "args": {k: _jsonable(v) for k, v in args.items()}})
            if r.status_code != 200:
                raise DataError(f"tutor-data {op}: HTTP {r.status_code}")
            return r.json()["result"]
        except (httpx.HTTPError, ValueError, KeyError) as e:  # ValueError: not JSON
            raise DataError(f"tutor-data {op}: {type(e).__name__}") from e

    def close(self) -> None:
        self._http.close()

    def sources(self, project_id: uuid.UUID) -> dict[str, uuid.UUID]:
        return {name: uuid.UUID(id_) for name, id_ in self._call("sources", project_id=project_id)}

    def chapters(self, project_id: uuid.UUID, source_id: uuid.UUID | None = None) -> list[str]:
        return self._call("chapters", project_id=project_id, source_id=source_id)

    def search_legs(self, project_id: uuid.UUID, query: str, query_vec: list[float], n: int,
                    source_id: uuid.UUID | None, like_prefix: str | None) -> list[list[uuid.UUID]]:
        legs = self._call("search_legs", project_id=project_id, query=query, vec=[float(x) for x in query_vec], n=n,
                          source_id=source_id, prefix=like_prefix)
        return [[uuid.UUID(i) for i in leg] for leg in legs]

    def hits(self, ids: list[uuid.UUID]) -> dict[uuid.UUID, Hit]:
        return {uuid.UUID(row[0]): Hit(*row[1:]) for row in self._call("hits", ids=ids)}

    def mastery(self, project_id: uuid.UUID, user_id: uuid.UUID) -> dict[Section, float | None]:
        rows = self._call("mastery", project_id=project_id, user_id=user_id, last_n=LAST_N)
        return {Section(uuid.UUID(r[0]), *r[1:4]): r[4] for r in rows}

    def section_chunks(self, source_id: uuid.UUID, section_key: str) -> list[ChunkRow]:
        return [tuple(r) for r in self._call("section_chunks", source_id=source_id, section_key=section_key)]

    def recent_questions(self, user_id: uuid.UUID, source_id: uuid.UUID, section_key: str, n: int) -> list[str]:
        return self._call("recent_questions", user_id=user_id, source_id=source_id, section_key=section_key, n=n)

    def section_ref(self, project_id: uuid.UUID, source: str, section_path: str) -> tuple[uuid.UUID, str] | None:
        row = self._call("section_ref", project_id=project_id, source=source, section_path=section_path)
        return None if row is None else (uuid.UUID(row[0]), row[1])

    def record_attempt(self, user_id: uuid.UUID, chat_id: uuid.UUID | None, source_id: uuid.UUID, section_key: str,
                       section_path: str, question: str, user_answer: str, score: int, feedback: str) -> None:
        self._call("record_attempt", user_id=user_id, chat_id=chat_id, source_id=source_id, section_key=section_key,
                   section_path=section_path, question=question, user_answer=user_answer, score=score,
                   feedback=feedback)

    def load_chat(self, chat_id: uuid.UUID, user_id: uuid.UUID) -> Chat | None:
        row = self._call("load_chat", chat_id=chat_id, user_id=user_id)
        if row is None:
            return None
        return Chat(*(_uuid(v) for v in row[:3]), row[3], ModelMessagesTypeAdapter.validate_python(row[4]))

    def append_history(self, chat_id: uuid.UUID, user_id: uuid.UUID, expected_len: int,
                       new_messages: list[ModelMessage]) -> bool:
        return self._call("append_history", chat_id=chat_id, user_id=user_id, expected_len=expected_len,
                          messages=ModelMessagesTypeAdapter.dump_json(new_messages).decode())

    def count_turn(self) -> int:
        return self._call("count_turn")

    def uncount_turn(self) -> None:
        self._call("uncount_turn")
