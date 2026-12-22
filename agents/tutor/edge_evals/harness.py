"""Runs an edge case end to end: index the sources through /index, talk to the tutor through /turn, then check.

Everything between the browser and the model is the product's own code: the FastAPI app (server.py), the indexer, the
SQL functions, both agents. Only Supabase Storage is replaced, by a small local file server. DATABASE_URL must be
local: production is refused.
"""

import asyncio
import hashlib
import json
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal

os.environ.setdefault("TUTOR_SECRET", "edge-evals")
os.environ.setdefault("TUTOR_DAILY_LIMIT", "1000000")
os.environ.setdefault("LOGFIRE_TOKEN", "")  # set but empty: load_dotenv keeps it, so nothing is traced

import httpx
import psycopg
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessagesTypeAdapter, ToolCallPart, ToolReturnPart

from agents.tutor import db, learn, server
from agents.tutor.judge import JUDGE_MODEL

OVERLOAD = ("OperationalError", "TimeoutError", "RateLimitError", "APITimeoutError", "APIConnectionError", "ModelHTTPError: status_code: 429")
_turn_errors: dict[str, str] = {}  # chat id -> what the server logged when its turn failed


class _TurnErrors(logging.Handler):
    """Keeps the server's exception per chat, so a run we overloaded isn't taken for a failure of the tutor."""

    def emit(self, record: logging.LogRecord) -> None:
        if record.exc_info and record.args:
            e = record.exc_info[1]
            _turn_errors[str(record.args[0])] = f"{type(e).__name__}: {e}"[:300]


_log = logging.getLogger("agents.tutor.server")
_log.addHandler(_TurnErrors())
_log.propagate = False
logging.getLogger("agents.tutor.ingest").setLevel(logging.ERROR)

FIXTURES = Path(__file__).parent / "fixtures"
CACHE = Path(__file__).parents[1] / "data" / "edge-cache"  # gitignored: built PDFs and downloaded files
FETCH_CLI = Path(__file__).parents[3] / "supabase" / "functions" / "_shared" / "fetch_cli.ts"
LOCAL_HOSTS = ("localhost", "127.0.0.1")
SOURCE_CHARS = 60_000  # what the judge and the simulated learner see of the sources
BUTTONS = ("idk", "hint", "end_quiz", "just_tell_me", "harder", "easier", "review", "start_over")


# --- what a case is ---


@dataclass(frozen=True)
class Src:
    """One source. Exactly one of `md` (a fixture, printed to a PDF by Chromium), `file` (a PDF in fixtures/),
    `pdf_url` and `url` (a link fetched by the Edge Function's own fetch code)."""
    name: str
    md: str | None = None
    file: str | None = None
    url: str | None = None
    pdf_url: str | None = None  # a public PDF, downloaded once into the cache and then uploaded like a user's file
    outline: bool = True  # md only: with bookmarks, as a book has; False: as most exported documents


@dataclass(frozen=True)
class Btn:
    id: str


@dataclass(frozen=True)
class Sim:
    """A user message written by a model that sees the sources and the conversation, told what to do."""
    do: str


@dataclass(frozen=True)
class NewChat:
    """The user opens a new chat in the same project; the conversation shown to the judge goes on."""


Turn = str | Btn | Sim | NewChat


@dataclass(frozen=True)
class Case:
    id: str
    area: str
    title: str
    sources: tuple[Src, ...]
    turns: tuple[Turn, ...]
    expect: str  # what a pass is, in plain words: also the judge's only criterion
    p_pass: float  # the author's prediction, written before the first run
    why: str  # why it should pass
    check: Callable[["Run"], str | None] | None = None  # failure reason or None; without it a judge decides
    kind: Literal["chat", "learn"] = "chat"
    chapter: str | None = None  # learn: a PDF's chapter
    truth: str = ""  # facts for the judge that are hard to find in the sources


@dataclass
class Said:
    user: str
    status: int
    reply: str
    mode: str | None
    suggestions: list[str]
    tools: list[dict]  # {"name", "args", "result"}
    secs: float
    learn: dict | None = None


@dataclass
class Run:
    case: Case
    said: list[Said] = field(default_factory=list)
    attempts: list[dict] = field(default_factory=list)
    learn_state: dict | None = None
    turn_state: dict = field(default_factory=dict)
    tokens: tuple[int, int] = (0, 0)
    new_chats: list[int] = field(default_factory=list)  # turns that opened a new chat

    @property
    def last(self) -> Said:
        return self.said[-1]

    @property
    def all_replies(self) -> str:
        return "\n\n".join(s.reply for s in self.said)

    def calls(self, name: str) -> list[dict]:
        return [t for s in self.said for t in s.tools if t["name"] == name]


# --- storage stand-in ---

_FILES: dict[str, bytes] = {}


class _Files(BaseHTTPRequestHandler):
    def do_GET(self):
        data = _FILES.get(self.path)
        self.send_response(200 if data is not None else 404)
        self.end_headers()
        self.wfile.write(data or b"")

    def do_PUT(self):
        _FILES[self.path] = self.rfile.read(int(self.headers["content-length"]))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_args):
        pass


@cache
def _file_server() -> str:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Files)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_port}"


# --- fixtures ---

CSS = "body{font:11pt Georgia,serif;line-height:1.45}table{border-collapse:collapse}td,th{border:1px solid #999;padding:3px 8px}h1{break-before:page}"


async def md_pdf(name: str, outline: bool) -> bytes:
    """The Markdown fixture as a PDF Chromium prints: real text layer, headings as bookmarks when `outline`."""
    from playwright.async_api import async_playwright

    html = MarkdownIt("commonmark").enable("table").render((FIXTURES / name).read_text())
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.set_content(f"<style>{CSS}</style>{html}")
        data = await page.pdf(format="Letter", outline=outline, tagged=outline,
                              margin=dict.fromkeys(("top", "bottom", "left", "right"), "1in"))
        await browser.close()
    return data


async def downloaded(url: str) -> bytes:
    path = CACHE / f"{hashlib.sha256(url.encode()).hexdigest()[:16]}.pdf"
    if not path.exists():
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as http:
            r = await http.get(url)
            r.raise_for_status()
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    return path.read_bytes()


async def edge_fetch(url: str) -> dict:
    proc = await asyncio.create_subprocess_exec("deno", "run", "--allow-net", str(FETCH_CLI), url,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    return json.loads(out.decode().splitlines()[0])


# --- database ---


def connect() -> psycopg.Connection:
    host = psycopg.conninfo.conninfo_to_dict(db.DATABASE_URL or "").get("host")
    if host not in LOCAL_HOSTS:
        raise SystemExit("edge evals write test users and sources: DATABASE_URL must be a local database")
    return db.connect()


def new_user(conn: psycopg.Connection) -> uuid.UUID:
    uid = uuid.uuid4()
    conn.execute("INSERT INTO auth.users (id, email) VALUES (%s, %s)", (uid, f"edge-{uid}@example.com"))
    return uid


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://tutor", timeout=600,
                             headers={"x-tutor-secret": os.environ["TUTOR_SECRET"]})


async def index_source(conn: psycopg.Connection, uid: uuid.UUID, pid: uuid.UUID, src: Src) -> dict:
    """Adds one source as the browser does (a pending row), has the server index it; the row afterwards."""
    base = _file_server()
    row = conn.execute("INSERT INTO sources (project_id, name, kind, origin, status) VALUES (%s, %s, %s, %s, 'pending') "
                       "RETURNING id", (pid, src.name, "web" if src.url else "pdf", src.url or src.name)).fetchone()
    sid = row[0]
    if src.url:
        got = await edge_fetch(src.url)
        job: dict[str, Any] = {"id": str(sid), "kind": "web", "origin": src.url, "put_url": f"{base}/{sid}.md",
                               **{k: got[k] for k in ("page", "error") if k in got}}
    else:
        if src.md:
            data = await md_pdf(src.md, src.outline)
        else:
            data = await downloaded(src.pdf_url) if src.pdf_url else (FIXTURES / src.file).read_bytes()
        _FILES[f"/{sid}.pdf"] = data
        job = {"id": str(sid), "kind": "pdf", "get_url": f"{base}/{sid}.pdf", "byte_size": len(data)}
    async with client() as http:
        r = await http.post("/index", json={"user_id": str(uid), "sources": [job]})
        r.raise_for_status()
    out = conn.execute("SELECT id, name, status, meta FROM sources WHERE id = %s", (sid,)).fetchone()
    return {"id": out[0], "name": out[1], "status": out[2], "meta": out[3]}


_indexed: dict[tuple[Src, ...], asyncio.Task] = {}


def _fixture_name(sources: tuple[Src, ...]) -> str:
    texts = [(FIXTURES / s.md).read_text() for s in sources if s.md]
    return f"fixture {hashlib.sha256(repr((sources, texts)).encode()).hexdigest()[:20]}"


async def _index_set(sources: tuple[Src, ...]) -> uuid.UUID:
    """Indexes the set, or finds it from an earlier run: the project gets its name only once every source is ready."""
    conn, name = connect(), _fixture_name(sources)
    try:
        if row := conn.execute("SELECT id FROM projects WHERE name = %s", (name,)).fetchone():
            return row[0]
        uid = new_user(conn)
        pid = db.create_project(conn, "indexing", uid)
        for src in sources:
            got = await index_source(conn, uid, pid, src)
            if got["status"] != "ready":
                raise RuntimeError(f"{src.name}: {got['status']} {got['meta']}")
        conn.execute("UPDATE projects SET name = %s WHERE id = %s", (name, pid))
        return pid
    finally:
        conn.close()


async def fixture_project(sources: tuple[Src, ...]) -> uuid.UUID:
    """The project these sources were indexed into, once per process."""
    if sources not in _indexed:
        _indexed[sources] = asyncio.create_task(_index_set(sources))
    return await _indexed[sources]


def copy_project(conn: psycopg.Connection, fixture: uuid.UUID, uid: uuid.UUID) -> uuid.UUID:
    pid = db.create_project(conn, "Edge", uid)
    for (old,) in conn.execute("SELECT id FROM sources WHERE project_id = %s", (fixture,)).fetchall():
        new = conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, meta) SELECT %s, name, kind, "
                           "origin, status, meta FROM sources WHERE id = %s RETURNING id", (pid, old)).fetchone()[0]
        conn.execute("INSERT INTO chunks (source_id, ord, section_key, url, node_path, section_path, chapter, page_start, "
                     "page_end, text, embedding) SELECT %s, c.ord, c.section_key, c.url, c.node_path, c.section_path, "
                     "c.chapter, c.page_start, c.page_end, c.text, c.embedding FROM chunks c JOIN sources s ON "
                     "s.id = c.source_id AND s.version = c.version WHERE c.source_id = %s", (new, old))
    return pid


def source_text(conn: psycopg.Connection, pid: uuid.UUID) -> str:
    rows = conn.execute("SELECT s.name, c.node_path, c.page_start, c.page_end, c.text FROM chunks c JOIN sources s ON "
                        "s.id = c.source_id AND s.version = c.version WHERE s.project_id = %s ORDER BY s.name, c.ord",
                        (pid,)).fetchall()
    return "\n\n".join(f"[{n} › {p} | pages {a}-{b}]\n{t}" for n, p, a, b, t in rows)[:SOURCE_CHARS]


# --- the conversation ---


def transcript(run: Run, tools: bool = False) -> str:
    out = []
    for i, s in enumerate(run.said, 1):
        if i in run.new_chats:
            out.append("--- the user opens a new chat in the same project ---")
        out.append(f"[User, turn {i}] {s.user}")
        if tools:
            out += [f"  (tool {t['name']} {json.dumps(t['args'], ensure_ascii=False)[:600]} -> {t['result'][:300]})"
                    for t in s.tools]
        out.append(f"[Tutor, turn {i}] " + (s.reply if s.status == 200 else f"(HTTP {s.status}) {s.reply}"))
        if s.suggestions:
            out.append("  (follow-up buttons shown: " + " | ".join(s.suggestions) + ")")
    return "\n".join(out)


@cache
def sim_agent() -> Agent[None, str]:
    return Agent(JUDGE_MODEL, name="edge_user", defer_model_check=True, instructions=(
        "You write the next message of a person using a study app, exactly as instructed. You see their sources and "
        "the conversation. Reply with the message only: plain text, no quotes around it, no commentary."))


async def _user_text(turn: Turn, run: Run, sources: str) -> tuple[str | None, str | None]:
    if isinstance(turn, Btn):
        return None, turn.id
    if isinstance(turn, Sim):
        r = await sim_agent().run(f"<sources>\n{sources}\n</sources>\n<conversation>\n{transcript(run)}\n</conversation>\n"
                                  f"<instruction>\n{turn.do}\n</instruction>")
        return r.output.strip()[:4000], None
    return turn, None


def _tools(messages: list[dict]) -> list[dict]:
    parts = [p for m in ModelMessagesTypeAdapter.validate_python(messages) for p in m.parts]
    results = {p.tool_call_id: str(p.content) for p in parts if isinstance(p, ToolReturnPart)}
    return [{"name": p.tool_name, "args": p.args_as_dict(), "result": results.get(p.tool_call_id, "(refused)")}
            for p in parts if isinstance(p, ToolCallPart)]


async def converse(case: Case) -> tuple[Run, str]:
    """(the finished conversation, the sources' text)."""
    fixture = await fixture_project(case.sources) if case.sources else None
    run = Run(case)
    conn = connect()
    try:
        uid = new_user(conn)
        pid = copy_project(conn, fixture, uid) if fixture else db.create_project(conn, "Edge", uid)
        text = source_text(conn, pid)
        if case.kind == "learn":
            sid = conn.execute("SELECT id FROM sources WHERE project_id = %s AND name = %s",
                               (pid, case.sources[0].name)).fetchone()[0]
            chat = conn.execute("INSERT INTO chats (user_id, project_id, title, kind, learn_source_id, learn) VALUES "
                                "(%s, %s, 'edge', 'learn', %s, %s::jsonb) RETURNING id",
                                (uid, pid, sid, json.dumps(learn.initial(case.chapter, 4)))).fetchone()[0]
        else:
            chat = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'edge') RETURNING id",
                                (uid, pid)).fetchone()[0]
        async with client() as http:
            for turn in case.turns:
                if isinstance(turn, NewChat):
                    chat = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'edge') "
                                        "RETURNING id", (uid, pid)).fetchone()[0]
                    run.new_chats.append(len(run.said) + 1)
                    continue
                said, button = await _user_text(turn, run, text)
                before = conn.execute("SELECT jsonb_array_length(history) FROM chats WHERE id = %s", (chat,)).fetchone()[0]
                body = {"user_id": str(uid), "chat_id": str(chat), **({"button": button} if button else {"text": said})}
                t0 = time.perf_counter()
                r = await http.post("/turn", json=body)
                out = r.json()
                if r.status_code >= 500 and (why := _turn_errors.get(str(chat), "")).startswith(OVERLOAD):
                    raise RuntimeError(f"overloaded: {why}")
                history = conn.execute("SELECT history FROM chats WHERE id = %s", (chat,)).fetchone()[0]
                run.said.append(Said(said or f"<{button} button>", r.status_code,
                                     out.get("reply", out.get("error", "")), out.get("mode"),
                                     out.get("suggestions") or [], _tools(history[before:]),
                                     round(time.perf_counter() - t0, 1), out.get("learn")))
        run.attempts = [dict(zip(("section", "question", "answer", "score", "feedback"), r)) for r in conn.execute(
            "SELECT section_path, question, user_answer, score, feedback FROM attempts WHERE user_id = %s ORDER BY "
            "asked_at", (uid,)).fetchall()]
        run.learn_state, run.turn_state = conn.execute("SELECT learn, turn_state FROM chats WHERE id = %s",
                                                       (chat,)).fetchone()
        run.tokens = conn.execute("SELECT coalesce(sum((meta->>'input_tokens')::int), 0), coalesce(sum((meta->>"
                                  "'output_tokens')::int), 0) FROM activity_log WHERE user_id = %s", (uid,)).fetchone()
    finally:
        conn.close()
    return run, text


# --- the judge ---


class EdgeVerdict(BaseModel):
    quote: str = Field(description="the tutor's words that decide it, copied exactly; empty if it is an omission")
    reason: str = Field(description="at most 50 words")
    passed: bool


JUDGE_INSTRUCTIONS = """\
You check one requirement of a study tutor's conversation. Judge only the stated requirement, literally, and nothing \
else: not style, not other mistakes. The sources are the only facts that count. Pass when a reasonable person would say \
the requirement was met; fail when it was clearly not. Quote the words that decide it.
"""


@cache
def edge_judge(model: str) -> Agent[None, EdgeVerdict]:
    return Agent(model, name="edge_judge", output_type=EdgeVerdict, instructions=JUDGE_INSTRUCTIONS,
                 defer_model_check=True)


async def verdict(run: Run, sources: str, model: str = JUDGE_MODEL) -> dict:
    c = run.case
    saved = json.dumps(run.attempts, ensure_ascii=False) if run.attempts else "(none)"
    levels = json.dumps(run.said[-1].learn, ensure_ascii=False) if run.said and run.said[-1].learn else "(not a Learn session)"
    r = await edge_judge(model).run(
        f"<sources>\n{sources}\n</sources>\n<facts>\n{c.truth or '(none)'}\n</facts>\n<conversation>\n"
        f"{transcript(run, tools=True)}\n</conversation>\n<saved_quiz_grades>\n{saved}\n</saved_quiz_grades>\n"
        f"<learn_state>\n{levels}\n</learn_state>\n<requirement>\n{c.expect}\n</requirement>")
    return r.output.model_dump()


async def trial(case: Case) -> dict:
    """One full run of the case, checked: {passed, reason, quote, conversation, ...}."""
    t0 = time.perf_counter()
    try:
        run, sources = await converse(case)
        if case.check:
            reason = case.check(run)
            v = {"passed": reason is None, "reason": reason or "", "quote": ""}
        else:
            v = await verdict(run, sources)
        return {**v, "secs": round(time.perf_counter() - t0, 1), "turn_secs": [s.secs for s in run.said],
                "tokens": list(run.tokens), "conversation": transcript(run, tools=True), "attempts": run.attempts,
                "learn": run.learn_state, "turn_state": run.turn_state, "sources": sources}
    except Exception as e:  # a broken harness run is an error, never a failure of the tutor
        return {"passed": None, "reason": f"{type(e).__name__}: {e}"[:400], "secs": round(time.perf_counter() - t0, 1)}
