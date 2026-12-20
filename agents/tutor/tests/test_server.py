import asyncio
import contextvars
import json
import os
import threading
import time
import uuid

import httpx

import psycopg
import pytest
from fastapi.testclient import TestClient
from pydantic_ai import models
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (ModelRequest, ModelResponse, RetryPromptPart, TextPart, ToolCallPart, ToolReturnPart,
                                  UserPromptPart)
from pydantic_ai.models.function import FunctionModel

from agents.tutor import db
from agents.tutor import store as stores
from agents.tutor.agent_token import agent_token
from agents.tutor.agent import study_agent
from agents.tutor.server import app
from agents.tutor.tests.conftest import JWT_SECRET, REST_URL, TEST_URL, source_id, user
from agents.tutor.tests.test_agent import add
from agents.tutor.tests.test_chats import new_chat
from agents.tutor.tests.test_db import FUNCTIONS

SECRET = "s3cret"
OK = {"X-Tutor-Secret": SECRET}


def last_prompt(messages) -> str:
    return [p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart)][-1]


async def echo(messages, _info):
    await asyncio.sleep(0.2)  # long enough for a second request to arrive mid-turn
    return ModelResponse(parts=[TextPart(f"re: {last_prompt(messages)}")])


@pytest.fixture(scope="module")
def rest_url():
    """PostgREST on the local test database (docker-compose.yml's `rest`), the same REST API Supabase serves."""
    try:
        httpx.get(f"{REST_URL}/", timeout=2)
    except httpx.TransportError:
        pytest.skip("needs PostgREST: docker compose -f agents/tutor/docker-compose.yml up -d")
    return REST_URL


STEADY_S = 0.3  # PostgREST can finish an earlier, mid-reset reload after ours; wait it out


def wait_for_functions(conn, url: str, token: str) -> None:
    """The schema was just recreated: mark it, have PostgREST reload its cache, and wait until the cache it serves
    has had the mark and every function for STEADY_S. A cache loaded mid-reset lacks the mark."""
    mark = str(uuid.uuid4())
    conn.execute(f"COMMENT ON SCHEMA tutor IS '{mark}'")
    conn.execute("NOTIFY pgrst, 'reload schema'")
    headers = {"Authorization": f"Bearer {token}", "Accept-Profile": "tutor"}
    wanted = {f"/rpc/{fn}" for fn in FUNCTIONS}
    deadline, ready_at = time.monotonic() + 10, None
    while (now := time.monotonic()) < deadline:
        api = httpx.get(f"{url}/", headers=headers).json()  # OpenAPI: info.title is the schema comment
        if api.get("info", {}).get("title") == mark and wanted <= set(api.get("paths", {})):
            ready_at = ready_at or now
            if now - ready_at >= STEADY_S:
                return
        else:
            ready_at = None
        time.sleep(0.05)
    pytest.fail(f"PostgREST never served the reloaded schema: {api.get('info')}")


@pytest.fixture(params=["local", "rest"])
def store_kind(request):
    return request.param


@pytest.fixture
def client(conn, monkeypatch, store_kind, request):
    monkeypatch.setenv("TUTOR_SECRET", SECRET)
    monkeypatch.setattr(db, "DATABASE_URL", TEST_URL)
    if store_kind == "rest":  # the deployed path: every read and write is an RPC as tutor_agent
        url, token = request.getfixturevalue("rest_url"), agent_token(JWT_SECRET)
        wait_for_functions(conn, url, token)
        monkeypatch.setattr(stores, "REST_PATH", "")  # bare PostgREST; Supabase mounts it at /rest/v1
        monkeypatch.setenv("SUPABASE_URL", url)
        monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-key")
        monkeypatch.setenv("TUTOR_AGENT_TOKEN", token)
        monkeypatch.setattr(db, "DATABASE_URL", None)  # any direct connection would fail
    else:
        monkeypatch.delenv("TUTOR_AGENT_TOKEN", raising=False)
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)  # a missed override fails, never calls out
    with TestClient(app) as c:
        yield c


def turn(client, uid, chat, text=None, headers=OK, **extra):
    body = {"user_id": str(uid), "chat_id": str(chat), **({} if text is None else {"text": text}), **extra}
    return client.post("/turn", json=body, headers=headers)


def answered(reply, chat, suggestions=()):
    return {"reply": reply, "chat_id": str(chat), "mode": "answer", "suggestions": list(suggestions),
            "quiz_section": None}


def chat_rows(conn, chat):
    return conn.execute("SELECT role, text FROM chat_messages WHERE chat_id = %s ORDER BY ord", (chat,)).fetchall()


def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_refuses_to_start_without_secret(monkeypatch):
    monkeypatch.delenv("TUTOR_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="TUTOR_SECRET"):
        with TestClient(app):
            pass


def test_turn_requires_secret(client, conn, monkeypatch):
    chat = new_chat(conn, uid := user(conn))
    monkeypatch.setattr(db, "DATABASE_URL", None)  # any DB access would fail with 502, not 401
    for headers in ({}, {"X-Tutor-Secret": "wrong"}):
        r = turn(client, uid, chat, "Q1", headers)
        assert r.status_code == 401 and set(r.json()) == {"error"}


def test_turn_unknown_or_foreign_chat_404(client, conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    chat = new_chat(conn, a)
    with study_agent().override(model=FunctionModel(echo)):
        for uid, chat_id in ((b, chat), (a, uuid.uuid4())):
            r = turn(client, uid, chat_id, "Q1")
            assert r.status_code == 404 and set(r.json()) == {"error"}
    assert chat_rows(conn, chat) == []
    assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 0


def test_turn_appends_history_and_returns_reply(client, conn):
    chat = new_chat(conn, uid := user(conn))
    before = conn.execute("SELECT updated_at FROM chats WHERE id = %s", (chat,)).fetchone()[0]
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "Q1").json() == answered("re: Q1", chat)
        assert turn(client, uid, chat, "Q2").json() == answered("re: Q2", chat)
    assert chat_rows(conn, chat) == [("user", "Q1"), ("assistant", "re: Q1"), ("user", "Q2"), ("assistant", "re: Q2")]
    assert conn.execute("SELECT updated_at FROM chats WHERE id = %s", (chat,)).fetchone()[0] > before


def test_concurrent_turns_one_wins_the_other_is_busy(client, conn):
    chat = new_chat(conn, uid := user(conn))
    codes, model_calls = [], []

    async def counted(messages, info):
        model_calls.append(1)
        return await echo(messages, info)

    with study_agent().override(model=FunctionModel(counted)):
        post = lambda q: codes.append(turn(client, uid, chat, q).status_code)  # noqa: E731
        # each thread carries the override, which lives in a context variable
        threads = [threading.Thread(target=contextvars.copy_context().run, args=(post, q)) for q in ("Q1", "Q2")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    assert sorted(codes) == [200, 409]
    rows = chat_rows(conn, chat)
    assert [r for r, _ in rows] == ["user", "assistant"] and rows[1][1] == f"re: {rows[0][1]}"
    assert len(model_calls) == 1  # the busy turn was refused before the model ran
    assert turns_today(conn) == 1  # and wasn't counted


def saved_elsewhere(conn, chat, uid):
    """A model that, mid-turn, lets another turn on the same chat save first."""
    async def model(messages, _info):
        db.append_history(conn, chat, uid, 0, [ModelRequest(parts=[UserPromptPart("other")]),
                                               ModelResponse(parts=[TextPart("re: other")])])
        return ModelResponse(parts=[TextPart(f"re: {last_prompt(messages)}")])
    return FunctionModel(model)


def test_model_error_leaves_history(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=FunctionModel(echo)):
        turn(client, uid, chat, "Q1")

    def broken(_messages, _info):
        raise RuntimeError("model down\nsecond line")

    with study_agent().override(model=FunctionModel(broken)):
        r = turn(client, uid, chat, "Q2")
    assert r.status_code == 502
    assert r.json() == {"error": "that turn failed; ask again"}  # fixed: no exception text to the browser
    assert chat_rows(conn, chat) == [("user", "Q1"), ("assistant", "re: Q1")]
    with study_agent().override(model=FunctionModel(echo)):  # the failed turn let go of the chat
        assert turn(client, uid, chat, "Q3").status_code == 200


def busy_until(conn, chat):
    return conn.execute("SELECT busy_until FROM chats WHERE id = %s", (chat,)).fetchone()[0]


def test_busy_chat_is_refused_before_the_model_and_not_counted(client, conn):
    chat = new_chat(conn, uid := user(conn))
    conn.execute("UPDATE chats SET busy_until = now() + interval '1 minute' WHERE id = %s", (chat,))

    def never(_messages, _info):
        pytest.fail("the model must not run for a busy chat")

    with study_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, "Q1")
    assert r.status_code == 409 and r.json() == {"error": "this chat is still answering; try again in a moment"}
    assert turns_today(conn) == 0


def test_expired_claim_is_reclaimable_and_a_saved_turn_lets_go(client, conn):
    chat = new_chat(conn, uid := user(conn))
    conn.execute("UPDATE chats SET busy_until = now() - interval '1 second' WHERE id = %s", (chat,))  # crashed server
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "Q1").status_code == 200
    assert busy_until(conn, chat) is None


def test_quiz_attempt_gets_user_and_chat(client, conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    chat = new_chat(conn, uid := user(conn))

    def grade(messages, _info):
        if any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[TextPart("graded")])
        return ModelResponse(parts=[ToolCallPart("record_grade", {
            "source": "Book", "section": "A › A1", "question": "Why?", "user_answer": "Because.", "score": 1,
            "feedback": "Partly right."})])

    with study_agent().override(model=FunctionModel(grade)):
        assert turn(client, uid, chat, "my answer").json()["reply"] == "graded"
    assert conn.execute("SELECT user_id, chat_id FROM attempts").fetchall() == [(uid, chat)]


def test_db_unreachable_hides_connection_details(client, conn, monkeypatch, store_kind):
    chat = new_chat(conn, uid := user(conn))
    if store_kind == "rest":
        real = os.environ["SUPABASE_URL"]
        monkeypatch.setenv("SUPABASE_URL", "http://127.0.0.1:1")
        assert turn(client, uid, chat, "Q1").json() == {"error": "the tutor can't reach its database; try again"}
        monkeypatch.setenv("SUPABASE_URL", real)
        monkeypatch.setenv("TUTOR_AGENT_TOKEN", agent_token("not-the-jwt-secret"))  # PostgREST says 401
        r = turn(client, uid, chat, "Q1")
        assert r.status_code == 502 and r.json() == {"error": "the tutor can't reach its database; try again"}
        return
    monkeypatch.setattr(db, "DATABASE_URL", "postgresql://secretuser:pw@127.0.0.1:1/nope")
    r = turn(client, uid, chat, "Q1")
    assert r.status_code == 502 and r.json() == {"error": "the tutor can't reach its database; try again"}
    monkeypatch.setattr(db, "DATABASE_URL", None)
    assert turn(client, uid, chat, "Q1").json() == {"error": "the tutor can't reach its database; try again"}


def test_bad_request_is_400_with_one_line_error(client, conn):
    # the Edge Function forwards the browser's body unchecked, so this is the only validation
    for text in ("", "  \n "):
        r = turn(client, user(conn), uuid.uuid4(), text)
        assert r.status_code == 400 and r.json() == {"error": "bad request: invalid text"}
    r = client.post("/turn", json={"user_id": "not-a-uuid-SECRETINPUT", "text": "x" * 4001}, headers=OK)
    assert r.status_code == 400 and r.json() == {"error": "bad request: invalid chat_id, text, user_id"}
    for body in ({"user_id": str(user(conn)), "chat_id": "", "text": "hi"}, {"user_id": str(user(conn))}):
        r = client.post("/turn", json=body, headers=OK)
        assert r.status_code == 400 and r.json()["error"].startswith("bad request: invalid chat_id")


def test_long_chat_keeps_full_history(client, conn):
    # the agent trims what the model sees to KEEP_MESSAGES; the saved history must stay whole
    chat = new_chat(conn, uid := user(conn))
    old = [m for i in range(20) for m in (ModelRequest(parts=[UserPromptPart(f"old{i}")]),
                                          ModelResponse(parts=[TextPart(f"re: old{i}")]))]
    db.save_history(conn, chat, old)
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "new").json()["reply"] == "re: new"
    rows = chat_rows(conn, chat)
    assert len(rows) == 42
    assert rows[:2] == [("user", "old0"), ("assistant", "re: old0")]
    assert rows[-2:] == [("user", "new"), ("assistant", "re: new")]


def test_mid_turn_db_error_hides_details(client, conn):
    chat = new_chat(conn, uid := user(conn))

    def db_down(_messages, _info):
        raise psycopg.OperationalError('connection to server at "pooler.example" failed: FATAL: user "secretuser"')

    with study_agent().override(model=FunctionModel(db_down)):
        r = turn(client, uid, chat, "Q1")
    assert r.status_code == 502 and r.json() == {"error": "the tutor can't reach its database; try again"}


def test_model_auth_error_hides_details(client, conn):
    chat = new_chat(conn, uid := user(conn))

    def bad_key(_messages, _info):
        raise ModelHTTPError(401, "gpt", {"message": "Incorrect API key provided: sk-ab***wxyz"})

    with study_agent().override(model=FunctionModel(bad_key)):
        r = turn(client, uid, chat, "Q1")
    assert r.status_code == 502 and r.json() == {"error": "the tutor's model is unavailable; try again"}
    assert chat_rows(conn, chat) == []


def test_turn_over_time_limit_is_504_and_saves_nothing(client, conn, monkeypatch):
    from agents.tutor import server

    chat = new_chat(conn, uid := user(conn))
    monkeypatch.setattr(server, "TURN_TIMEOUT_S", 0.05)  # echo sleeps 0.2 s
    with study_agent().override(model=FunctionModel(echo)):
        r = turn(client, uid, chat, "Q1")
    assert r.status_code == 504 and r.json() == {"error": server.TOO_SLOW}
    assert chat_rows(conn, chat) == []


def test_turn_and_its_data_calls_end_before_the_edge_gives_up():
    # Edge Function wall clock ~150 s; the turn, then claim, begin_turn, save and release at up to 10 s each
    # (finish_turn runs after the response is sent)
    from agents.tutor import server

    assert server.TURN_TIMEOUT_S == 100
    assert server.TURN_TIMEOUT_S + 4 * stores.TIMEOUT_S < 150


def test_chat_saved_mid_turn_is_409_and_keeps_the_other_turn(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=saved_elsewhere(conn, chat, uid)):
        r = turn(client, uid, chat, "Q1")
    assert r.status_code == 409 and r.json() == {"error": "this chat is still answering; try again in a moment"}
    assert chat_rows(conn, chat) == [("user", "other"), ("assistant", "re: other")]


def turns_today(conn) -> int:
    """Today's (UTC) turns against the daily cap: those that reached or are reaching the model, not end_quiz."""
    return conn.execute("SELECT count(*) FROM activity_log WHERE kind = 'turn' AND outcome IN ('pending', 'ok', "
                        "'failed') AND meta->>'button' IS DISTINCT FROM 'end_quiz' "
                        "AND created_at >= date_trunc('day', now(), 'UTC')").fetchone()[0]


def turn_rows(conn) -> list[tuple[str, dict]]:
    return conn.execute("SELECT outcome, meta FROM activity_log ORDER BY id").fetchall()


def test_daily_limit_is_shared_by_everyone(client, conn, monkeypatch):
    from agents.tutor import server

    monkeypatch.setattr(server, "DAILY_LIMIT", 2)
    a, b = user(conn, "a@test"), user(conn, "b@test")
    chat_a, chat_b = new_chat(conn, a), new_chat(conn, b)
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, a, chat_a, "Q1").status_code == 200
        assert turn(client, b, chat_b, "Q1").status_code == 200
        r = turn(client, b, chat_b, "Q2")
    assert r.status_code == 429 and r.json() == {"error": server.LIMIT_REACHED}
    assert chat_rows(conn, chat_b) == [("user", "Q1"), ("assistant", "re: Q1")]
    assert turns_today(conn) == 2  # the refused turn doesn't count


def test_new_day_starts_at_zero(client, conn, monkeypatch):
    from agents.tutor import server

    monkeypatch.setattr(server, "DAILY_LIMIT", 1)
    conn.execute("INSERT INTO activity_log (user_id, kind, created_at) VALUES (gen_random_uuid(), 'turn', "
                 "date_trunc('day', now(), 'UTC') - interval '1 second')")
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "Q1").status_code == 200
    assert turns_today(conn) == 1


def test_turns_that_reached_the_model_stay_counted(client, conn, monkeypatch):
    # the model bills for them, so a failure after it started can't be used to dodge the daily cap
    from agents.tutor import server

    chat = new_chat(conn, uid := user(conn))

    def broken(_messages, _info):
        raise RuntimeError("model down")

    with study_agent().override(model=FunctionModel(broken)):
        assert turn(client, uid, chat, "Q1").status_code == 502
    monkeypatch.setattr(server, "TURN_TIMEOUT_S", 0.05)
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "Q1").status_code == 504
    monkeypatch.setattr(server, "TURN_TIMEOUT_S", 100)
    with study_agent().override(model=saved_elsewhere(conn, chat, uid)):
        assert turn(client, uid, chat, "Q1").status_code == 409
    assert turns_today(conn) == 3
    assert [o for o, _ in turn_rows(conn)] == ["failed"] * 3
    assert busy_until(conn, chat) is None  # every failure let go of the chat


def test_failures_before_the_model_dont_count(client, conn, monkeypatch):
    from agents.tutor import server

    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, uuid.uuid4(), "Q1").status_code == 404
        monkeypatch.setattr(server, "DAILY_LIMIT", 0)
        assert turn(client, uid, chat, "Q1").status_code == 429
    assert turns_today(conn) == 0
    assert [o for o, _ in turn_rows(conn)] == ["limit"]  # logged, not counted
    assert busy_until(conn, chat) is None


def test_tools_read_through_the_store(client, conn, monkeypatch):
    from agents.tutor import ingest
    from agents.tutor.tests.test_agent import fake_embed

    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › Gears", "Invented gears passage.", 1)
    add(conn, "10. Later › Cogs", "Invented cogs passage.", 9)
    chat = new_chat(conn, uid := user(conn))
    db.record_attempt(conn, uid, None, source_id(conn), "1. Intro › Gears", "1. Intro › Gears", "Old q?", "a", 1, "f")

    def model(messages, _info):
        returns = [str(p.content) for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if returns:
            return ModelResponse(parts=[TextPart("\n---\n".join(returns))])
        return ModelResponse(parts=[ToolCallPart("search_sources", {"query": "gears", "source": "book", "chapter": "1"}),
                                    ToolCallPart("start_quiz", {"scope": "1"})])

    with study_agent().override(model=FunctionModel(model)):
        reply = turn(client, uid, chat, "Q1").json()["reply"]
    searched, quiz = reply.split("\n---\n")
    assert searched == "[Book › 1. Intro › Gears, p. 1]\nInvented gears passage."
    assert quiz.startswith("Source: Book\nSection: 1. Intro › Gears\n\n[Book › 1. Intro › Gears, p. 1]")
    assert quiz.endswith("Recently asked (don't repeat):\n- Old q?")


def test_rest_api_refuses_the_browser_roles(rest_url, conn):
    # through the REST API itself: no token (anon) or a signed-in user's token can't call the agent's functions
    wait_for_functions(conn, rest_url, agent_token(JWT_SECRET))
    profile = {"Content-Profile": "tutor", "Accept-Profile": "tutor"}
    for headers in ({}, {"Authorization": f"Bearer {agent_token(JWT_SECRET, role='authenticated')}"}):
        r = httpx.post(f"{rest_url}/rpc/begin_turn", json={"uid": str(uuid.uuid4()), "chat": None, "turn_meta": {}},
                       headers={**profile, **headers})
        assert r.status_code in (401, 403), r.text
    assert turns_today(conn) == 0


# --- quiz mode and suggestions (§3.6, §5.7, §5.8) ---

SUGGESTED = ["Next question", "Explain what I missed"]
BLOCK = "\n\n<suggestions>\n- Next question\n- Explain what I missed\n</suggestions>"
GRADE = {"source": "Book", "section": "A › A1", "question": "Why?", "user_answer": "Because.", "score": 1,
         "feedback": "Partly right."}
OPEN = {"mode": "quiz_question", "suggestions": [], "quiz_section": "A › A1", "hint_used": False}


def tools_then(calls, text, prompts=None):
    """A model that calls these tools once, then replies `text`; `prompts` collects the user prompt it was sent."""
    def model(messages, _info):
        if prompts is not None:
            prompts.append(last_prompt(messages))
        if not calls or any(isinstance(p, (ToolReturnPart, RetryPromptPart)) for p in messages[-1].parts):
            return ModelResponse(parts=[TextPart(text)])
        return ModelResponse(parts=[ToolCallPart(name, args) for name, args in calls])
    return FunctionModel(model)


def never(_messages, _info):
    pytest.fail("the model must not run")


def set_state(conn, chat, state):
    conn.execute("UPDATE chats SET turn_state = %s::jsonb WHERE id = %s", (json.dumps(state), chat))


def state(conn, chat) -> dict:
    return conn.execute("SELECT turn_state FROM chats WHERE id = %s", (chat,)).fetchone()[0]


def test_start_quiz_opens_a_question_without_suggestions(client, conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=tools_then([("start_quiz", {"scope": "A"})], "Why do widgets spin?" + BLOCK)):
        r = turn(client, uid, chat, "Quiz me on A")
    assert r.json() == {"reply": "Why do widgets spin?", "chat_id": str(chat), "mode": "quiz_question",
                        "suggestions": [], "quiz_section": "A › A1"}
    assert state(conn, chat) == {**OPEN, "question_ord": 2}
    assert chat_rows(conn, chat)[-1] == ("assistant", "Why do widgets spin?")


def test_the_open_question_is_marked_by_its_row_through_follow_ups_and_hints(client, conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=tools_then([], "Widgets spin." + BLOCK)):
        turn(client, uid, chat, "What are widgets?")
    with study_agent().override(model=tools_then([("start_quiz", {"scope": "A"})], "Why do widgets spin?")):
        turn(client, uid, chat, "Quiz me on A")
    with study_agent().override(model=tools_then([], "Gears mesh.")):
        turn(client, uid, chat, "What is a gear?")
    with study_agent().override(model=tools_then([], "Think about friction.")):
        turn(client, uid, chat, via="button", button="hint")
    ord_ = state(conn, chat)["question_ord"]
    assert conn.execute("SELECT text FROM chat_messages WHERE chat_id = %s AND ord = %s",
                        (chat, ord_)).fetchone() == ("Why do widgets spin?",)  # the row the browser marks


def test_start_quiz_with_no_matching_section_is_an_answer(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=tools_then([("start_quiz", {"scope": "Zebra"})], "Nothing to quiz." + BLOCK)):
        assert turn(client, uid, chat, "Quiz me on Zebra").json() == answered("Nothing to quiz.", chat, SUGGESTED)


def test_record_grade_closes_the_question_with_suggestions(client, conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    chat = new_chat(conn, uid := user(conn))
    set_state(conn, chat, OPEN)
    with study_agent().override(model=tools_then([("record_grade", GRADE)], "Partly right." + BLOCK)):
        r = turn(client, uid, chat, "Because.")
    assert r.json() == {"reply": "Partly right.", "chat_id": str(chat), "mode": "quiz_grade",
                        "suggestions": SUGGESTED, "quiz_section": None}
    assert state(conn, chat) == {"mode": "quiz_grade", "suggestions": SUGGESTED, "quiz_section": None,
                                 "hint_used": False}


def test_record_grade_that_retries_keeps_the_question_open(client, conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    chat = new_chat(conn, uid := user(conn))
    set_state(conn, chat, OPEN)
    with study_agent().override(model=tools_then([("record_grade", {**GRADE, "section": "Nope"})], "Hmm.")):
        r = turn(client, uid, chat, "Because.")
    assert (r.json()["mode"], r.json()["quiz_section"]) == ("quiz_question", "A › A1")


def test_follow_up_mid_quiz_keeps_the_question_open_and_drops_suggestions(client, conn):
    chat = new_chat(conn, uid := user(conn))
    set_state(conn, chat, {**OPEN, "hint_used": True})
    with study_agent().override(model=tools_then([], "Gears mesh." + BLOCK)):
        r = turn(client, uid, chat, "What is a gear?")
    assert r.json() == {"reply": "Gears mesh.", "chat_id": str(chat), "mode": "quiz_question", "suggestions": [],
                        "quiz_section": "A › A1"}
    assert state(conn, chat) == {**OPEN, "hint_used": True}  # still used: Hint stays off for this question
    assert chat_rows(conn, chat)[-1] == ("assistant", "Gears mesh.")  # block stripped even when dropped


def test_answer_saves_suggestions_and_strips_them_from_history(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=tools_then([], "Tool calls act." + BLOCK)):
        assert turn(client, uid, chat, "Q1").json() == answered("Tool calls act.", chat, SUGGESTED)
    assert chat_rows(conn, chat) == [("user", "Q1"), ("assistant", "Tool calls act.")]
    assert state(conn, chat) == {"mode": "answer", "suggestions": SUGGESTED, "quiz_section": None, "hint_used": False}
    parts = conn.execute("SELECT p->>'content' FROM chats, jsonb_array_elements(history) m, "
                         "jsonb_array_elements(m->'parts') p WHERE id = %s", (chat,)).fetchall()
    assert parts and not any("suggestions>" in (c or "") for (c,) in parts)  # in no part, not just the transcript
    assert turn_rows(conn)[0][1]["via"] == "typed"  # the default


def test_invalid_suggestions_become_empty(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=tools_then([], "Answer.\n<suggestions>\n" + "x" * 81 + "\n</suggestions>")):
        assert turn(client, uid, chat, "Q1").json() == answered("Answer.", chat)
    with study_agent().override(model=tools_then([], "Answer.\n<suggestions>\ncut off")):
        assert turn(client, uid, chat, "Q2").json() == answered("Answer.", chat)


def test_hint_button_keeps_the_question_open_once(client, conn):
    chat = new_chat(conn, uid := user(conn))
    set_state(conn, chat, OPEN)
    prompts = []
    with study_agent().override(model=tools_then([], "Think about friction.", prompts)):
        r = turn(client, uid, chat, via="button", button="hint")
    assert (r.json()["mode"], r.json()["suggestions"], r.json()["quiz_section"]) == ("quiz_question", [], "A › A1")
    assert prompts == ["Give me a hint."]  # the server writes the text
    assert state(conn, chat) == {**OPEN, "hint_used": True}
    assert chat_rows(conn, chat) == [("user", "Give me a hint."), ("assistant", "Think about friction.")]
    with study_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, via="button", button="hint")
    assert r.status_code == 409 and r.json() == {"error": "hint already used for this question"}
    assert turns_today(conn) == 1 and busy_until(conn, chat) is None
    assert turn_rows(conn)[0][1]["button"] == "hint"


def test_idk_button_records_a_zero_and_closes_the_question(client, conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    chat = new_chat(conn, uid := user(conn))
    set_state(conn, chat, OPEN)
    prompts = []
    grade = {**GRADE, "user_answer": "I don't know.", "score": 0}
    with study_agent().override(model=tools_then([("record_grade", grade)], "It spins because…" + BLOCK, prompts)):
        r = turn(client, uid, chat, button="idk")  # via defaults to "button"
    assert (r.json()["mode"], r.json()["suggestions"]) == ("quiz_grade", SUGGESTED)
    assert prompts[0] == "I don't know."
    assert conn.execute("SELECT score FROM attempts").fetchall() == [(0,)]
    assert turn_rows(conn)[0][1]["via"] == "button"


def test_end_quiz_makes_no_model_call_and_is_not_counted(client, conn, monkeypatch):
    from agents.tutor import server

    monkeypatch.setattr(server, "DAILY_LIMIT", 0)  # free: not refused by the cap either
    chat = new_chat(conn, uid := user(conn))
    set_state(conn, chat, OPEN)
    with study_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, via="button", button="end_quiz")
    assert r.json() == answered("Quiz ended. Ask anything, or start another quiz.", chat)
    assert chat_rows(conn, chat) == [("user", "End quiz."),
                                     ("assistant", "Quiz ended. Ask anything, or start another quiz.")]
    assert state(conn, chat) == {"mode": "answer", "suggestions": [], "quiz_section": None, "hint_used": False}
    assert turns_today(conn) == 0
    assert turn_rows(conn) == [("ok", {"via": "button", "button": "end_quiz", "mode": "answer"})]
    assert busy_until(conn, chat) is None


def test_buttons_need_an_open_question(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=FunctionModel(never)):
        for button in ("idk", "hint", "end_quiz"):
            r = turn(client, uid, chat, via="button", button=button)
            assert r.status_code == 409 and r.json() == {"error": "no quiz question is open"}, button
    assert turn_rows(conn) == [] and chat_rows(conn, chat) == []
    assert busy_until(conn, chat) is None


def test_text_or_button_validation(client, conn):
    uid, chat = user(conn), uuid.uuid4()
    for extra in ({"text": "hi", "button": "hint"}, {}, {"button": "hint", "via": "typed"}, {"button": "other"},
                  {"text": "hi", "via": "button"}, {"text": "hi", "via": "shout"}):
        r = turn(client, uid, chat, **extra)
        assert r.status_code == 400 and r.json()["error"].startswith("bad request: invalid"), extra


def test_turn_logs_its_activity(client, conn):
    chat = new_chat(conn, uid := user(conn))
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "Q1", via="chip").status_code == 200
    ((outcome, meta),) = turn_rows(conn)
    assert outcome == "ok" and (meta["via"], meta["button"], meta["mode"]) == ("chip", None, "answer")
    assert meta["latency_ms"] >= 200 and meta["input_tokens"] > 0 and meta["output_tokens"] > 0
    assert conn.execute("SELECT user_id, chat_id, kind, counted FROM activity_log").fetchall() == [
        (uid, chat, "turn", True)]  # a typed (or chip, or starter) turn uses the monthly allowance


# --- the monthly message allowance (§4.5.1) ---


def used_up(conn, uid, n=100) -> None:
    conn.execute("INSERT INTO activity_log (user_id, kind, counted, outcome) "
                 "SELECT %s, 'turn', true, 'ok' FROM generate_series(1, %s)", (uid, n))


def test_at_the_monthly_limit_a_turn_is_refused_before_the_model(client, conn):
    from agents.tutor.tests.test_shell import resets_on

    chat = new_chat(conn, uid := user(conn))
    used_up(conn, uid)
    with study_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, "Q1")
    assert r.status_code == 429
    assert r.json() == {"error": "limit", "limit": "messages", "used": 100, "max": 100, "resets_on": resets_on()}
    assert list(r.json()) == ["error", "limit", "used", "max", "resets_on"]
    assert chat_rows(conn, chat) == [] and busy_until(conn, chat) is None
    assert turns_today(conn) == 100  # the refused one isn't counted


def test_free_buttons_work_at_the_monthly_limit(client, conn):
    chat = new_chat(conn, uid := user(conn))
    used_up(conn, uid)
    for button in ("hint", "idk"):
        set_state(conn, chat, OPEN)
        with study_agent().override(model=FunctionModel(echo)):
            assert turn(client, uid, chat, via="button", button=button).status_code == 200, button
    assert conn.execute("SELECT counted, outcome FROM activity_log WHERE meta ? 'button' ORDER BY id").fetchall() == [
        (False, "ok"), (False, "ok")]


def test_a_failed_turn_gives_its_message_back(client, conn):
    chat = new_chat(conn, uid := user(conn))
    used_up(conn, uid, 99)

    def broken(_messages, _info):
        raise RuntimeError("model down")

    with study_agent().override(model=FunctionModel(broken)):
        assert turn(client, uid, chat, "Q1").status_code == 502
    with study_agent().override(model=FunctionModel(echo)):
        assert turn(client, uid, chat, "Q2").status_code == 200
        assert turn(client, uid, chat, "Q3").status_code == 429
