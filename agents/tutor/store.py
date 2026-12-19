"""What the agent reads and writes during a chat. Every op is one Postgres function in schema tutor (functions.sql);
a Store calls them either over a psycopg connection (CLI, evals, local server) or over Supabase's REST API as role
tutor_agent (the deployed server: its Daytona sandbox reaches only port 443, not Postgres).
"""

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

import httpx
import psycopg
from psycopg.types.json import Jsonb
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter

LAST_N = 3  # mastery: mean of the user's last 3 scores per section
REST_PATH = "/rest/v1"  # Supabase's PostgREST mount; a bare PostgREST (tests) serves at the root
TIMEOUT_S = 10

# rpc(function name, named args, scalar) -> rows as dicts, or the value of a scalar function
Rpc = Callable[[str, dict[str, Any], bool], Any]


@dataclass(frozen=True)
class Hit:
    node_path: str
    section_path: str
    page_start: int | None
    page_end: int | None
    text: str
    source: str
    url: str | None


@dataclass(frozen=True)
class Section:
    source_id: uuid.UUID
    source: str
    section_key: str
    section_path: str


@dataclass(frozen=True)
class Chat:
    id: uuid.UUID
    user_id: uuid.UUID
    project_id: uuid.UUID
    title: str
    history: list[ModelMessage]


@dataclass(frozen=True)
class Catalog:
    sources: dict[str, uuid.UUID]  # name -> id, by name
    chapter_rows: list[tuple[uuid.UUID, str]]  # (source_id, chapter), by chapter

    def chapters(self, source_id: uuid.UUID | None = None) -> list[str]:
        """Distinct chapters in order, of one source or all."""
        return list(dict.fromkeys(ch for sid, ch in self.chapter_rows if source_id in (None, sid)))


@dataclass(frozen=True)
class Claim:
    """A chat this turn holds until `busy_until` (claim_chat); saving or release_chat lets go."""
    chat: Chat
    busy_until: str  # as Postgres returned it, passed back verbatim to release only this claim


Busy = Literal["busy"]
BUSY: Busy = "busy"  # another turn holds the chat

ChunkRow = tuple[str, str, int | None, int | None, str, str | None]  # node_path, section_path, pages, text, url


def _uuid(v: Any) -> uuid.UUID:
    return v if isinstance(v, uuid.UUID) else uuid.UUID(v)


class Store:
    def __init__(self, rpc: Rpc, close: Callable[[], None] = lambda: None):
        self._rpc = rpc
        self.close = close

    def catalog(self, project_id: uuid.UUID) -> Catalog:
        out = self._rpc("catalog", {"p_project_id": project_id}, True)
        return Catalog({name: _uuid(id_) for name, id_ in out["sources"]},
                       [(_uuid(sid), ch) for sid, ch in out["chapters"]])

    def search(self, project_id: uuid.UUID, query: str, query_vec: list[float], k: int = 6, n: int = 30,
               source_id: uuid.UUID | None = None, section_prefix: str | None = None) -> list[Hit]:
        """Hybrid search; `section_prefix` is matched literally (no LIKE wildcards)."""
        rows = self._rpc("search", {
            "p_project_id": project_id, "p_query": query, "p_k": k, "p_n": n, "p_source_id": source_id,
            "p_vec": json.dumps([float(x) for x in query_vec], separators=(",", ":")),
            "p_section_prefix": section_prefix}, False)
        return [Hit(**r) for r in rows]

    def mastery(self, project_id: uuid.UUID, user_id: uuid.UUID) -> dict[Section, float | None]:
        rows = self._rpc("mastery", {"p_project_id": project_id, "p_user_id": user_id, "p_last_n": LAST_N}, True)
        return {Section(_uuid(sid), source, key, path): None if m is None else float(m)
                for sid, source, key, path, m in rows}

    def quiz_material(self, source_id: uuid.UUID, section_key: str, user_id: uuid.UUID,
                      recent: int) -> tuple[list[ChunkRow], list[str]]:
        """The section's chunks in reading order, and the user's last `recent` questions on it."""
        out = self._rpc("quiz_material", {"p_source_id": source_id, "p_section_key": section_key,
                                          "p_user_id": user_id, "p_recent": recent}, True)
        return [tuple(r) for r in out["chunks"]], out["recent"]

    def section_ref(self, project_id: uuid.UUID, source: str, section_path: str) -> tuple[uuid.UUID, str] | None:
        rows = self._rpc("section_ref", {"p_project_id": project_id, "p_source": source,
                                         "p_section_path": section_path}, False)
        return (_uuid(rows[0]["source_id"]), rows[0]["section_key"]) if rows else None

    def record_attempt(self, user_id: uuid.UUID, chat_id: uuid.UUID | None, source_id: uuid.UUID, section_key: str,
                       section_path: str, question: str, user_answer: str, score: int, feedback: str) -> None:
        self._rpc("record_attempt", {
            "p_user_id": user_id, "p_chat_id": chat_id, "p_source_id": source_id, "p_section_key": section_key,
            "p_section_path": section_path, "p_question": question, "p_user_answer": user_answer, "p_score": score,
            "p_feedback": feedback}, True)

    def claim_chat(self, chat_id: uuid.UUID, user_id: uuid.UUID) -> Claim | Busy | None:
        """Holds the user's chat for this turn; BUSY if another turn holds it, None if missing or someone else's."""
        r = self._rpc("claim_chat", {"p_chat_id": chat_id, "p_user_id": user_id}, True)
        if r is None:
            return None
        if not r["claimed"]:
            return BUSY
        chat = Chat(_uuid(r["id"]), _uuid(r["user_id"]), _uuid(r["project_id"]), r["title"],
                    ModelMessagesTypeAdapter.validate_python(r["history"]))
        return Claim(chat, r["busy_until"])

    def release_chat(self, claim: Claim) -> None:
        self._rpc("release_chat", {"p_chat_id": claim.chat.id, "p_user_id": claim.chat.user_id,
                                   "p_busy_until": claim.busy_until}, True)

    def append_history(self, chat_id: uuid.UUID, user_id: uuid.UUID, expected_len: int,
                       new_messages: list[ModelMessage]) -> bool:
        """Saves the turn and lets go of the chat, only if the history is still `expected_len` long (as claimed)."""
        messages = json.loads(ModelMessagesTypeAdapter.dump_json(new_messages))
        return self._rpc("append_history", {"p_chat_id": chat_id, "p_user_id": user_id,
                                            "p_expected_len": expected_len, "p_messages": messages}, True)

    def bump_turns(self, delta: int) -> int:
        """Adds delta to today's site-wide turn count; returns the new count."""
        return self._rpc("bump_turns", {"p_delta": delta}, True)


def local(conn: psycopg.Connection) -> Store:
    """The functions over a direct connection."""

    def rpc(fn: str, args: dict[str, Any], scalar: bool) -> Any:
        named = ", ".join(f"{k} => %({k})s" for k in args)
        params = {k: Jsonb(v) if isinstance(v, (list, dict)) else v for k, v in args.items()}
        if scalar:
            return conn.execute(f"SELECT tutor.{fn}({named})", params).fetchone()[0]
        cur = conn.execute(f"SELECT * FROM tutor.{fn}({named})", params)
        names = [c.name for c in cur.description]
        return [dict(zip(names, row)) for row in cur.fetchall()]

    return Store(rpc, conn.close)


class DataError(RuntimeError):
    """The REST call failed: unreachable, slow, or refused. The message names the function and status only."""


def _jsonable(v: Any) -> Any:
    return str(v) if isinstance(v, uuid.UUID) else v


def rest(url: str, anon_key: str, token: str, transport: httpx.BaseTransport | None = None) -> Store:
    """The functions through Supabase's REST API (PostgREST RPC) as the JWT's role, tutor_agent."""
    http = httpx.Client(base_url=f"{url.rstrip('/')}{REST_PATH}", timeout=TIMEOUT_S, transport=transport, headers={
        "apikey": anon_key, "Authorization": f"Bearer {token}",
        "Content-Profile": "tutor", "Accept-Profile": "tutor"})

    def rpc(fn: str, args: dict[str, Any], _scalar: bool) -> Any:
        try:
            r = http.post(f"/rpc/{fn}", json={k: _jsonable(v) for k, v in args.items()})
            if r.status_code not in (200, 204):
                raise DataError(f"rpc {fn}: HTTP {r.status_code}")
            return r.json() if r.content else None
        except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
            raise DataError(f"rpc {fn}: {type(e).__name__}") from e

    return Store(rpc, http.close)
