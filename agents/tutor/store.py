"""What the agent reads and writes during a chat. Every op is one Postgres function in schema tutor (functions.sql);
a Store calls them either over a psycopg connection (CLI, evals, local server) or over Supabase's REST API as role
tutor_agent (the deployed server: its Daytona sandbox reaches only port 443, not Postgres).
"""

import json
import uuid
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from statistics import fmean
from typing import Any, Literal

import httpx
import psycopg
from psycopg.types.json import Jsonb
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter

LAST_N = 3  # mastery: mean of the user's last 3 scores per section
REST_PATH = "/rest/v1"  # Supabase's PostgREST mount; a bare PostgREST (tests) serves at the root
TIMEOUT_S = 10
# The background indexing job's calls (nobody is waiting on them) sit out a stalled database: on 2026-12-26 Supabase's
# small instance stalled (likely swapping) after an idle spell and took over 10 s to answer them. Longer than their
# statement_timeout in functions.sql (50 s), so Postgres normally gives up and rolls back before the client does.
INDEX_TIMEOUT_S = 60
INDEX_RPCS = frozenset({"claim_source", "record_snapshot", "reserve_source_bytes", "stage_source_chunks",
                        "commit_source_index", "fail_source"})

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
    turn_state: dict[str, Any]  # {mode, suggestions, quiz_section, hint_used, question_ord}; {} at first
    kind: Literal["chat", "learn"] = "chat"  # a Learn session (step 4) is a chat of kind 'learn'


@dataclass(frozen=True)
class LearnContext:
    """A Learn chat's chapter and saved session state (learn.py's State)."""
    source_id: uuid.UUID
    source: str
    source_kind: Literal["pdf", "web"]
    chapter: str | None  # a PDF's chapter (see ingest); None: the whole (web) source
    state: dict[str, Any]
    outline: list[str]  # the chapter's section paths, in reading order
    words: int


@dataclass(frozen=True)
class Catalog:
    sources: dict[str, uuid.UUID]  # name -> id, by name
    chapter_rows: list[tuple[uuid.UUID, str]]  # (source_id, chapter), by chapter
    collections: dict[str, list[uuid.UUID]] = field(default_factory=dict)  # collection -> its source ids, by name

    def chapters(self, source_ids: Collection[uuid.UUID] | None = None) -> list[str]:
        """Distinct chapters in order, of some sources or all."""
        return list(dict.fromkeys(ch for sid, ch in self.chapter_rows if source_ids is None or sid in source_ids))

    def source_ids(self, name: str) -> list[uuid.UUID]:
        """The source with this name, else every source of the collection with it (case-insensitive); [] if none."""
        n = name.lower()
        return ([i for s, i in self.sources.items() if s.lower() == n]
                or next((ids for c, ids in self.collections.items() if c.lower() == n), []))


@dataclass(frozen=True)
class Claim:
    """A chat this turn holds until `busy_until` (claim_chat); saving or release_chat lets go."""
    chat: Chat
    busy_until: str  # as Postgres returned it, passed back verbatim to release only this claim


Busy = Literal["busy"]
BUSY: Busy = "busy"  # another turn holds the chat

ChunkRow = tuple[str, str, int | None, int | None, str, str | None]  # node_path, section_path, pages, text, url


def rrf(rankings: list[list[Any]], k: int = 60) -> list[Any]:
    """Fuse rankings by the sum of 1/(k + rank), rank 1-based; ties keep first appearance."""
    scores: dict[Any, float] = {}
    for ranking in rankings:
        for rank, id_ in enumerate(ranking, start=1):
            scores[id_] = scores.get(id_, 0.0) + 1 / (k + rank)
    return sorted(scores, key=lambda id_: -scores[id_])


def _uuid(v: Any) -> uuid.UUID:
    return v if isinstance(v, uuid.UUID) else uuid.UUID(v)


class Store:
    def __init__(self, rpc: Rpc, close: Callable[[], None] = lambda: None):
        self._rpc = rpc
        self.close = close

    def catalog(self, project_id: uuid.UUID) -> Catalog:
        out = self._rpc("catalog", {"project": project_id}, True)
        collections: dict[str, list[uuid.UUID]] = {}
        for _name, id_, collection in out["sources"]:
            if collection:
                collections.setdefault(collection, []).append(_uuid(id_))
        return Catalog({name: _uuid(id_) for name, id_, _ in out["sources"]},
                       [(_uuid(sid), ch) for sid, ch in out["chapters"]], collections)

    def search(self, project_id: uuid.UUID, query: str, query_vec: list[float], k: int = 6, n: int = 30,
               source_ids: Sequence[uuid.UUID] | None = None, section_prefix: str | None = None) -> list[Hit]:
        """Hybrid search: the vector and full-text top n, fused by reciprocal rank, top k; within `source_ids` if
        given. `section_prefix` is matched literally."""
        # Arrays go as Postgres literals, like `vec`: the same text over psycopg and PostgREST.
        srcs = None if source_ids is None else "{" + ",".join(str(i) for i in source_ids) + "}"
        rows = self._rpc("search_candidates", {
            "project": project_id, "query": query, "n": n, "srcs": srcs, "prefix": section_prefix,
            "vec": json.dumps([float(x) for x in query_vec], separators=(",", ":"))}, False)
        rows = sorted(rows, key=lambda r: (r["leg"], r["rnk"]))  # vector leg first, so it wins rrf's ties
        hits = {r["id"]: Hit(r["node_path"], r["section_path"], r["page_start"], r["page_end"], r["text"],
                             r["source"], r["url"]) for r in rows}
        legs = [[r["id"] for r in rows if r["leg"] == leg] for leg in (1, 2)]
        return [hits[id_] for id_ in rrf(legs)[:k]]

    def mastery(self, project_id: uuid.UUID, user_id: uuid.UUID) -> dict[Section, float | None]:
        """Every current section of the project -> mean of the user's last LAST_N scores, or None if never asked."""
        rows = self._rpc("mastery", {"project": project_id, "uid": user_id, "last_n": LAST_N}, True)
        return {Section(_uuid(sid), source, key, path): fmean(scores) if scores else None
                for sid, source, key, path, scores in rows}

    def quiz_material(self, source_id: uuid.UUID, section_key: str, user_id: uuid.UUID,
                      recent: int) -> tuple[list[ChunkRow], list[str]]:
        """The section's chunks in reading order, and the user's last `recent` questions on it."""
        out = self._rpc("quiz_material", {"src": source_id, "section": section_key, "uid": user_id,
                                          "recent": recent}, True)
        return [tuple(r) for r in out["chunks"]], out["recent"]

    def section_ref(self, project_id: uuid.UUID, source: str, section_path: str) -> tuple[uuid.UUID, str] | None:
        rows = self._rpc("section_ref", {"project": project_id, "source_name": source,
                                         "path": section_path}, False)
        return (_uuid(rows[0]["source_id"]), rows[0]["section_key"]) if rows else None

    def record_attempt(self, user_id: uuid.UUID, chat_id: uuid.UUID | None, source_id: uuid.UUID, section_key: str,
                       section_path: str, question: str, user_answer: str, score: int, feedback: str) -> None:
        self._rpc("record_attempt", {
            "uid": user_id, "chat": chat_id, "src": source_id, "section": section_key, "path": section_path,
            "question": question, "answer": user_answer, "score": score, "feedback": feedback}, True)

    def claim_chat(self, chat_id: uuid.UUID, user_id: uuid.UUID) -> Claim | Busy | None:
        """Holds the user's chat for this turn; BUSY if another turn holds it, None if missing or someone else's."""
        r = self._rpc("claim_chat", {"chat": chat_id, "uid": user_id}, True)
        if r is None:
            return None
        if not r["claimed"]:
            return BUSY
        chat = Chat(_uuid(r["id"]), _uuid(r["user_id"]), _uuid(r["project_id"]), r["title"],
                    ModelMessagesTypeAdapter.validate_python(r["history"]), r["turn_state"], r.get("kind", "chat"))
        return Claim(chat, r["busy_until"])

    def release_chat(self, claim: Claim) -> None:
        self._rpc("release_chat", {"chat": claim.chat.id, "uid": claim.chat.user_id,
                                   "claimed_until": claim.busy_until}, True)

    def append_history(self, chat_id: uuid.UUID, user_id: uuid.UUID, expected_len: int,
                       new_messages: list[ModelMessage], turn_state: dict[str, Any] | None = None) -> bool:
        """Saves the turn with the chat's new turn_state and lets go of the chat, only if the history is still
        `expected_len` long (as claimed)."""
        messages = json.loads(ModelMessagesTypeAdapter.dump_json(new_messages))
        return self._rpc("append_history", {"chat": chat_id, "uid": user_id, "expected_len": expected_len,
                                            "messages": messages, "state": turn_state or {}}, True)

    def learn_context(self, chat_id: uuid.UUID, user_id: uuid.UUID) -> LearnContext | None:
        """The user's Learn chat's chapter and state; None if it isn't one."""
        r = self._rpc("learn_context", {"chat": chat_id, "uid": user_id}, True)
        if r is None:
            return None
        return LearnContext(_uuid(r["source_id"]), r["source"], r["source_kind"], r["chapter"], r["learn"],
                            r["outline"], int(r["words"]))

    def save_learn_turn(self, chat_id: uuid.UUID, user_id: uuid.UUID, expected_len: int,
                        new_messages: list[ModelMessage], turn_state: dict[str, Any], learn: dict[str, Any]) -> bool:
        """append_history for a Learn chat, saving its new session state with the turn."""
        messages = json.loads(ModelMessagesTypeAdapter.dump_json(new_messages))
        return self._rpc("save_learn_turn", {"chat": chat_id, "uid": user_id, "expected_len": expected_len,
                                             "messages": messages, "state": turn_state, "learn_state": learn}, True)

    def restart_learn(self, chat_id: uuid.UUID, user_id: uuid.UUID, learn: dict[str, Any]) -> bool:
        """Start over: empties the Learn chat, saves the fresh state and lets go of the chat."""
        return self._rpc("restart_learn", {"chat": chat_id, "uid": user_id, "learn_state": learn}, True)

    def begin_turn(self, user_id: uuid.UUID, chat_id: uuid.UUID | None, meta: dict[str, Any],
                   counts: bool = False) -> tuple[int, int] | dict[str, Any]:
        """Logs a pending turn: (its id, today's site-wide count of turns that reached the model, this one included).
        `counts` takes one of the user's monthly messages; with none left, nothing is logged as pending and the result
        is the 429 body {"error": "limit", "limit", "used", "max", "resets_on"}."""
        r = self._rpc("begin_turn", {"uid": user_id, "chat": chat_id, "turn_meta": meta, "counts": counts}, True)
        if "error" in r:
            return {k: r[k] for k in ("error", "limit", "used", "max", "resets_on")}  # the contract's key order
        return r["id"], r["today"]

    def finish_turn(self, turn_id: int, outcome: Literal["ok", "failed", "limit"], meta: dict[str, Any]) -> None:
        """Settles a pending turn; 'limit' (refused before the model) leaves it out of the daily count."""
        self._rpc("finish_turn", {"turn": turn_id, "result": outcome, "turn_meta": meta}, True)

    # --- indexing uploads (step 5, §5.4, §5.5); `lease` is claim_source's, passed back verbatim ---

    def claim_source(self, source_id: uuid.UUID, user_id: uuid.UUID, real_size: int | None) -> dict[str, Any] | None:
        """{"claimed": true, "lease", "project_id", "name", "kind"}; {"claimed": false[, "error"]} if another job holds
        it, it is ready, or its real size no longer fits (then it failed as no_storage); None if missing or not the
        user's."""
        return self._rpc("claim_source", {"source": source_id, "uid": user_id, "real_size": real_size}, True)

    def reserve_source_bytes(self, source_id: uuid.UUID, lease: str, estimate: int) -> bool:
        """Whether the passages fit the user's knowledge base; False: the source failed as too_big."""
        return self._rpc("reserve_source_bytes", {"source": source_id, "lease": lease, "estimate": estimate}, True)

    def stage_source_chunks(self, source_id: uuid.UUID, lease: str, passages: list[dict[str, Any]]) -> int:
        return self._rpc("stage_source_chunks", {"source": source_id, "lease": lease, "passages": passages}, True)

    def commit_source_index(self, source_id: uuid.UUID, lease: str, info: dict[str, Any]) -> dict[str, Any]:
        """Swaps to the staged passages; {"project_id", "busy": the project's sources still pending or indexing}."""
        return self._rpc("commit_source_index", {"source": source_id, "lease": lease, "info": info}, True)

    def fail_source(self, source_id: uuid.UUID, lease: str, error: str) -> None:
        self._rpc("fail_source", {"source": source_id, "lease": lease, "error": error}, True)

    def record_snapshot(self, source_id: uuid.UUID, lease: str, size: int, title: str) -> bool:
        """Whether a link's snapshot fits the user's file storage (and names a new link after its page title); False:
        the source failed as no_storage."""
        return self._rpc("record_snapshot", {"source": source_id, "lease": lease, "size": size, "page_title": title},
                         True)

    def set_starter_prompts(self, project_id: uuid.UUID, prompts: list[str]) -> None:
        self._rpc("set_starter_prompts", {"project": project_id, "prompts": prompts}, True)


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
    http = httpx.Client(base_url=f"{url.rstrip('/')}{REST_PATH}", transport=transport, headers={
        "apikey": anon_key, "Authorization": f"Bearer {token}",
        "Content-Profile": "tutor", "Accept-Profile": "tutor"})

    def rpc(fn: str, args: dict[str, Any], _scalar: bool) -> Any:
        try:
            r = http.post(f"/rpc/{fn}", json={k: _jsonable(v) for k, v in args.items()},
                          timeout=INDEX_TIMEOUT_S if fn in INDEX_RPCS else TIMEOUT_S)
            if r.status_code not in (200, 204):
                raise DataError(f"rpc {fn}: HTTP {r.status_code}")
            return r.json() if r.content else None
        except (httpx.HTTPError, ValueError) as e:  # ValueError: not JSON
            raise DataError(f"rpc {fn}: {type(e).__name__}") from e

    return Store(rpc, http.close)
