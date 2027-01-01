# ruff: noqa: F811  (pytest fixtures imported from test_server are test parameters)
"""Learn end to end below the browser: the SQL functions (start_learn_session, learn_chapters, learn_context,
restart_learn) and /turn on a Learn chat, over both store transports."""

import json
import uuid

import psycopg
import pytest
from pydantic_ai.models.function import FunctionModel

from agents.tutor import db
from agents.tutor import store as stores
from agents.tutor.learn_agent import SKILL, learn_agent, session_instructions
from agents.tutor.tests.conftest import project, user
from agents.tutor.tests.test_projects import as_user, chunk
from agents.tutor.tests.test_server import (  # noqa: F401
    busy_until,
    chat_rows,
    client,
    never,
    rest_url,
    store_kind,
    tools_then,
    turn,
    turn_rows,
    used_up,
)

PDF_OUTLINE = ["1. Basics › Tokens", "1. Basics › Sampling", "1. Basics › Attention", "1. Basics › Caching"]


def material(conn, email: str = "a@test") -> dict:
    """The user's project with a PDF of two chapters (4 sections in chapter 1) and a web lesson."""
    pid = project(conn, "Study", email)
    pdf = db.upsert_source(conn, pid, "Book", "pdf", "book.pdf")
    for i, path in enumerate([*PDF_OUTLINE, "2. Later › Only"]):
        chunk(conn, pdf, i, path, path, text="one two three")
    web = db.upsert_source(conn, pid, "Lesson", "web", "https://x.test/lesson")
    conn.execute("UPDATE sources SET meta = '{\"collection\": \"Course\", \"sort_order\": 1}' WHERE id = %s", (web,))
    for i, path in enumerate(["Lesson", "Lesson › Part"]):
        chunk(conn, web, i, "https://x.test/lesson", path, url="https://x.test/lesson")
    return {"pid": pid, "pdf": pdf, "web": web, "uid": user(conn, email)}


def call(conn, uid, sql: str, *args):
    with conn.transaction():
        as_user(conn, uid)
        return conn.execute(sql, args).fetchone()[0]


def start(conn, uid, source, chapter=None, goal=4):
    return call(conn, uid, "SELECT tutor.start_learn_session(%s, %s, %s)", source, chapter, goal)


# --- SQL ---

def test_start_learn_session_creates_once_per_chapter_with_the_starting_state(conn):
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics", 5)
    assert start(conn, m["uid"], m["pdf"], "1. Basics", 4) == chat  # resumed; the goal stays
    other = start(conn, m["uid"], m["pdf"], "2. Later")
    lesson = start(conn, m["uid"], m["web"])
    assert len({chat, other, lesson}) == 3
    row = conn.execute("SELECT kind, learn_source_id, learn->>'chapter', title, project_id FROM chats WHERE id = %s",
                       (chat,)).fetchone()
    assert row == ("learn", m["pdf"], "1. Basics", "1. Basics", m["pid"])
    assert conn.execute("SELECT title, learn->'chapter' FROM chats WHERE id = %s", (lesson,)).fetchone() == (
        "Lesson", None)


@pytest.mark.parametrize("which,chapter,goal", [("pdf", None, 4), ("pdf", "9. Nope", 4), ("web", "Lesson", 4),
                                                ("pdf", "1. Basics", 3)])
def test_start_learn_session_refuses_bad_chapters_and_goals(conn, which, chapter, goal):
    m = material(conn)
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        start(conn, m["uid"], m[which], chapter, goal)


def test_start_learn_session_refuses_someone_elses_or_a_hidden_source(conn):
    m = material(conn)
    b = user(conn, "b@test")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        start(conn, b, m["web"])
    conn.execute("UPDATE sources SET hidden_at = now() WHERE id = %s", (m["web"],))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        start(conn, m["uid"], m["web"])
    assert conn.execute("SELECT count(*) FROM chats").fetchone() == (0,)


def test_learn_chapters_lists_each_chapter_with_its_session(conn):
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics")
    conn.execute("UPDATE chats SET learn = learn || %s::jsonb WHERE id = %s", (json.dumps({
        "phase": "learning", "subskills": [{"name": "Tokens", "sections": [], "level": 2, "placed": True}]}), chat))
    rows = call(conn, m["uid"], "SELECT tutor.learn_chapters(%s)", m["pid"])
    assert [(r["source"], r["chapter"], r["kind"], r["collection"]) for r in rows] == [
        ("Lesson", None, "web", "Course"), ("Book", "1. Basics", "pdf", None), ("Book", "2. Later", "pdf", None)]
    assert rows[1]["words"] == 12 and rows[0]["session"] is None
    s = rows[1]["session"]
    assert (s["chat_id"], s["phase"], s["goal_level"], s["subskills"]) == (
        str(chat), "learning", 4, [{"name": "Tokens", "level": 2, "placed": True}])
    assert call(conn, user(conn, "b@test"), "SELECT tutor.learn_chapters(%s)", m["pid"]) == []


def learn_store(conn, kind, request) -> stores.Store:
    if kind == "local":
        return db.local(conn)
    from agents.tutor.agent_token import agent_token
    from agents.tutor.tests.conftest import JWT_SECRET
    from agents.tutor.tests.test_server import wait_for_functions
    url = request.getfixturevalue("rest_url")
    wait_for_functions(conn, url, agent_token(JWT_SECRET))
    return stores.rest(url.removesuffix("/rest/v1"), "anon", agent_token(JWT_SECRET))


@pytest.mark.parametrize("kind", ["local", "rest"])
def test_learn_context_and_restart_through_the_store(conn, kind, request, monkeypatch):
    monkeypatch.setattr(stores, "REST_PATH", "")
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics")
    store = learn_store(conn, kind, request)
    ctx = store.learn_context(chat, m["uid"])
    assert (ctx.source_id, ctx.source, ctx.source_kind, ctx.chapter) == (m["pdf"], "Book", "pdf", "1. Basics")
    assert ctx.outline == PDF_OUTLINE
    assert [(p.section_path, p.text, p.source) for p in ctx.passages] == [  # in reading order, this chapter only
        (path, "one two three", "Book") for path in PDF_OUTLINE]
    assert store.learn_context(chat, user(conn, "b@test")) is None
    assert store.learn_context(uuid.uuid4(), m["uid"]) is None
    assert store.claim_chat(chat, m["uid"]).chat.kind == "learn"
    assert not store.restart_learn(chat, user(conn, "b@test"), "1. Basics")
    assert store.restart_learn(chat, m["uid"], "1. Basics")
    assert conn.execute("SELECT learn, history, busy_until FROM chats WHERE id = %s", (chat,)).fetchone() == (
        {"chapter": "1. Basics"}, [], None)
    assert store.learn_context(chat, m["uid"]) == ctx  # still the same chapter
    store.close() if kind == "rest" else None


def test_a_chapter_too_long_to_load_comes_with_its_outline_only(conn):
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics")
    conn.execute("UPDATE chunks SET text = repeat('x', 30000) WHERE source_id = %s", (m["pdf"],))
    assert db.local(conn).learn_context(chat, m["uid"]).passages is not None  # 120,000 characters still load
    conn.execute("UPDATE chunks SET text = repeat('x', 30001) WHERE source_id = %s", (m["pdf"],))
    ctx = db.local(conn).learn_context(chat, m["uid"])
    assert ctx.passages is None and ctx.outline == PDF_OUTLINE
    brief = session_instructions(ctx)
    assert "search_sources(source='Book', chapter='1. Basics')" in brief and "- 1. Basics › Caching" in brief


# --- /turn ---

def learn_chat(conn, history: bool = False) -> tuple[uuid.UUID, uuid.UUID]:
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics")
    if history:
        from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
        db.save_history(conn, chat, [ModelRequest(parts=[UserPromptPart("Let's begin.")]),
                                     ModelResponse(parts=[TextPart("What is a token?")])])
    return m["uid"], chat


def test_a_learn_turn_is_the_skill_the_chapter_and_one_search_tool(client, conn):
    from pydantic_ai.messages import ModelResponse, TextPart
    uid, chat = learn_chat(conn)
    seen = []

    def model(messages, info):
        seen.append((messages, info))
        return ModelResponse(parts=[TextPart("What does a tokenizer produce?")])

    with learn_agent().override(model=FunctionModel(model)):
        r = turn(client, uid, chat, "Let's begin.", via="starter")
        assert turn(client, uid, chat, "Pieces of words.").status_code == 200
    assert r.status_code == 200, r.text
    assert r.json() == {"reply": "What does a tokenizer produce?", "chat_id": str(chat), "mode": "learn",
                        "suggestions": [], "quiz_section": None}
    (_, first), (messages, second) = seen
    assert SKILL in first.instructions and "Trigger phrases" not in first.instructions
    assert "'1. Basics'" in first.instructions and "[Book › 1. Basics › Caching" in first.instructions
    assert "2. Later" not in first.instructions  # only this chapter
    assert first.instructions == second.instructions  # so the prompt cache holds the chapter
    assert [t.name for t in first.function_tools] == ["search_sources"]
    assert len(messages) == 3  # the whole conversation
    assert chat_rows(conn, chat) == [("user", "Let's begin."), ("assistant", "What does a tokenizer produce?"),
                                     ("user", "Pieces of words."), ("assistant", "What does a tokenizer produce?")]
    assert conn.execute("SELECT turn_state FROM chats WHERE id = %s", (chat,)).fetchone()[0]["mode"] == "learn"
    assert [(o, m["mode"]) for o, m in turn_rows(conn)] == [("ok", "learn")] * 2
    assert conn.execute("SELECT counted FROM activity_log").fetchall() == [(True,)] * 2
    assert busy_until(conn, chat) is None


def test_start_over_makes_no_model_call_is_free_and_empties_the_session(client, conn, monkeypatch):
    from agents.tutor import server

    monkeypatch.setattr(server, "DAILY_LIMIT", 0)
    uid, chat = learn_chat(conn, history=True)
    used_up(conn, uid)
    with learn_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, via="button", button="start_over")
    assert r.status_code == 200 and (r.json()["reply"], r.json()["mode"]) == ("", "learn")
    assert chat_rows(conn, chat) == [] and busy_until(conn, chat) is None
    assert turn_rows(conn)[-1] == ("ok", {"via": "button", "button": "start_over", "mode": "learn"})
    today = conn.execute("SELECT tutor.begin_turn(gen_random_uuid(), NULL, '{}')").fetchone()[0]["today"]
    assert today == 101  # the 100 used up plus this probe: start_over doesn't count against the daily cap


def test_start_over_is_refused_in_plain_chats_and_quiz_buttons_in_learn(client, conn):
    from agents.tutor.tests.test_chats import new_chat

    plain = new_chat(conn, uid := user(conn))
    r = turn(client, uid, plain, via="button", button="start_over")
    assert r.status_code == 409 and r.json() == {"error": "that button is only for Learn sessions"}
    _, chat = learn_chat(conn, history=True)
    for button in ("idk", "hint", "end_quiz"):
        r = turn(client, uid, chat, via="button", button=button)
        assert r.status_code == 409 and r.json() == {"error": "no quiz question is open"}, button
    assert turn_rows(conn) == []


def test_a_failed_learn_turn_saves_nothing(client, conn):
    uid, chat = learn_chat(conn)

    def broken(_messages, _info):
        raise RuntimeError("model down")

    with learn_agent().override(model=FunctionModel(broken)):
        assert turn(client, uid, chat, "Let's begin.", via="starter").status_code == 502
    assert chat_rows(conn, chat) == [] and busy_until(conn, chat) is None


def test_learn_asks_astra_for_medium_effort(monkeypatch):
    from openai.resources.responses import AsyncResponses
    from pydantic_ai import Agent

    from agents.tutor.learn_agent import LEARN_MODEL, LEARN_SETTINGS
    sent = {}

    async def create(self, **body):
        sent.update(body)
        raise RuntimeError("not sent")
    monkeypatch.setattr(AsyncResponses, "create", create)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    assert LEARN_MODEL.endswith(":gpt-6.3-astra") and learn_agent().model_settings == LEARN_SETTINGS
    with pytest.raises(RuntimeError, match="not sent"):  # the live site's provider; no request leaves
        Agent("openai:gpt-6.3-astra", model_settings=LEARN_SETTINGS).run_sync("hi")
    assert sent["model"] == "gpt-6.3-astra" and sent["reasoning"] == {"effort": "medium"}


@pytest.mark.parametrize("query", ["", "  "])
def test_an_empty_search_is_answered_not_sent(monkeypatch, query):
    import asyncio
    from types import SimpleNamespace

    from agents.tutor import agent, ingest

    async def embed(_text):
        raise AssertionError("the embeddings API rejects an empty string")
    monkeypatch.setattr(ingest, "embed_query", embed)
    assert asyncio.run(agent.search_sources(SimpleNamespace(deps=None), query)) == agent.EMPTY_QUERY
