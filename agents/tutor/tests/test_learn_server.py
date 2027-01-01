# ruff: noqa: F811  (pytest fixtures imported from test_server are test parameters)
"""Learn mode end to end below the browser: the SQL functions (start_learn_session, learn_chapters, learn_context,
save_learn_turn, restart_learn) and /turn on a Learn chat, over both store transports."""

import json
import uuid

import psycopg
import pytest
from pydantic_ai.models.function import FunctionModel

from agents.tutor import db, learn
from agents.tutor import store as stores
from agents.tutor.learn_agent import learn_agent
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
    row = conn.execute("SELECT kind, learn_source_id, learn, title, project_id FROM chats WHERE id = %s",
                       (chat,)).fetchone()
    assert row == ("learn", m["pdf"], learn.initial("1. Basics", 5), "1. Basics", m["pid"])
    assert conn.execute("SELECT title, learn FROM chats WHERE id = %s", (lesson,)).fetchone() == (
        "Lesson", learn.initial(None, 4))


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
def test_learn_context_save_and_restart_through_the_store(conn, kind, request, monkeypatch):
    monkeypatch.setattr(stores, "REST_PATH", "")
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics")
    store = learn_store(conn, kind, request)
    ctx = store.learn_context(chat, m["uid"])
    assert (ctx.source_id, ctx.source, ctx.source_kind, ctx.chapter, ctx.words) == (m["pdf"], "Book", "pdf",
                                                                                     "1. Basics", 12)
    assert ctx.outline == PDF_OUTLINE and ctx.state == learn.initial("1. Basics", 4)
    assert store.learn_context(chat, user(conn, "b@test")) is None
    assert store.learn_context(uuid.uuid4(), m["uid"]) is None
    claim = store.claim_chat(chat, m["uid"])
    assert claim.chat.kind == "learn"
    new = {**ctx.state, "turn": 1}
    assert store.save_learn_turn(chat, m["uid"], 0, [], {"mode": "learn"}, new)
    assert not store.save_learn_turn(chat, m["uid"], 5, [], {"mode": "learn"}, new)  # stale length
    assert conn.execute("SELECT learn, turn_state, busy_until FROM chats WHERE id = %s", (chat,)).fetchone() == (
        new, {"mode": "learn"}, None)
    assert store.restart_learn(chat, m["uid"], learn.initial("1. Basics", 4))
    assert not store.restart_learn(chat, user(conn, "b@test"), {})
    assert conn.execute("SELECT learn, history FROM chats WHERE id = %s", (chat,)).fetchone() == (
        learn.initial("1. Basics", 4), [])
    store.close() if kind == "rest" else None


# --- /turn ---

SUBSKILLS = {"subskills": [{"name": n, "sections": [p]} for n, p in zip(["Tokens", "Sampling", "Attention", "Caching"],
                                                                         PDF_OUTLINE)]}


def learn_chat(conn, state: dict | None = None, history: bool = False) -> tuple[uuid.UUID, uuid.UUID]:
    m = material(conn)
    chat = start(conn, m["uid"], m["pdf"], "1. Basics")
    if state is not None:
        conn.execute("UPDATE chats SET learn = %s::jsonb WHERE id = %s", (json.dumps(state), chat))
    if history:
        from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
        db.save_history(conn, chat, [ModelRequest(parts=[UserPromptPart("Let's begin.")]),
                                     ModelResponse(parts=[TextPart("What is a token?")])])
    return m["uid"], chat


def saved(conn, chat) -> dict:
    return conn.execute("SELECT learn FROM chats WHERE id = %s", (chat,)).fetchone()[0]


def test_a_learn_turn_runs_the_learn_agent_and_saves_the_state_the_tools_made(client, conn):
    uid, chat = learn_chat(conn)
    prompts = []
    calls = [("set_subskills", SUBSKILLS),
             ("record_check", {"subskills": ["Tokens"], "result": "correct", "kind": "diagnostic", "difficulty": 2})]
    with learn_agent().override(model=tools_then(calls, "First: what does a tokenizer produce?", prompts)):
        r = turn(client, uid, chat, "Let's begin.", via="starter")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["mode"], body["suggestions"], body["quiz_section"]) == ("learn", [], None)
    assert body["learn"] == {"phase": "diagnostic", "goal_level": 4, "diagnostic_checks": 1, "question_open": True,
                             "hint_used": False, "next_action": "answer",
                             "subskills": [{"name": "Tokens", "level": 2, "placed": True, "gaps": []},
                                           {"name": "Sampling", "level": 0, "placed": False, "gaps": []},
                                           {"name": "Attention", "level": 0, "placed": False, "gaps": []},
                                           {"name": "Caching", "level": 0, "placed": False, "gaps": []}]}
    s = saved(conn, chat)
    assert s["turn"] == 1 and s["question_open"] and [c["subskills"] for c in s["checks"]] == [["Tokens"]]
    assert chat_rows(conn, chat) == [("user", "Let's begin."), ("assistant", "First: what does a tokenizer produce?")]
    assert prompts[0] == "Let's begin."
    ((outcome, meta),) = turn_rows(conn)
    assert outcome == "ok" and meta["mode"] == "learn" and meta["phase"] == "diagnostic"
    assert conn.execute("SELECT counted FROM activity_log").fetchall() == [(True,)]
    assert busy_until(conn, chat) is None


def test_the_learn_agent_sees_its_session_and_refusals_come_back_as_tool_results(client, conn):
    uid, chat = learn_chat(conn)
    seen = {}

    def model(messages, info):
        from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
        seen["instructions"] = info.instructions
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if returns:
            return ModelResponse(parts=[TextPart(str(returns[-1].content))])
        return ModelResponse(parts=[ToolCallPart("set_phase", {"phase": "final"})])

    with learn_agent().override(model=FunctionModel(model)):
        r = turn(client, uid, chat, "Let's begin.", via="starter")
    assert r.json()["reply"].startswith("Refused") and saved(conn, chat)["phase"] == "diagnostic"
    assert "1. Basics › Caching" in seen["instructions"] and "set_subskills first" in seen["instructions"]
    assert "Socratic" in seen["instructions"]


def question_open(state=None) -> dict:
    return {**(state or learn.initial("1. Basics", 4)), "question_open": True}


def test_idk_and_hint_are_free_and_need_an_open_question(client, conn):
    uid, chat = learn_chat(conn, history=True)
    used_up(conn, uid)
    with learn_agent().override(model=FunctionModel(never)):
        for button in ("idk", "hint"):
            r = turn(client, uid, chat, via="button", button=button)
            assert r.status_code == 409 and r.json() == {"error": "no Learn question is open"}, button
    conn.execute("UPDATE chats SET learn = %s::jsonb WHERE id = %s", (json.dumps(question_open()), chat))
    prompts = []
    with learn_agent().override(model=tools_then([], "Think about the vocabulary. What does it map text to?",
                                                 prompts)):
        r = turn(client, uid, chat, via="button", button="hint")
    assert r.status_code == 200 and r.json()["learn"]["hint_used"] and prompts == ["Give me a hint."]
    with learn_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, via="button", button="hint")
    assert r.status_code == 409 and r.json() == {"error": "hint already used for this question"}
    assert saved(conn, chat)["events"] == [{"kind": "hint", "turn": 1}]
    assert conn.execute("SELECT counted FROM activity_log WHERE meta->>'button' = 'hint'").fetchall() == [(False,)]


@pytest.mark.parametrize("button,text", [("just_tell_me", "Just tell me."), ("harder", "Make the questions harder."),
                                         ("easier", "Make the questions easier.")])
def test_just_tell_me_harder_and_easier_are_counted(client, conn, button, text):
    uid, chat = learn_chat(conn, question_open(), history=True)
    prompts = []
    with learn_agent().override(model=tools_then([], "Tokens are ids. Now: why do counts matter?", prompts)):
        assert turn(client, uid, chat, via="button", button=button).status_code == 200
    assert prompts[0] == text
    assert conn.execute("SELECT counted FROM activity_log").fetchall() == [(True,)]


def test_start_over_makes_no_model_call_is_free_and_resets_the_session(client, conn, monkeypatch):
    from agents.tutor import server

    monkeypatch.setattr(server, "DAILY_LIMIT", 0)
    uid, chat = learn_chat(conn, {**learn.initial("1. Basics", 5), "turn": 7, "phase": "learning"}, history=True)
    used_up(conn, uid)
    with learn_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, via="button", button="start_over")
    assert r.status_code == 200
    assert r.json()["reply"] == "" and r.json()["learn"]["next_action"] == "start"
    assert saved(conn, chat) == learn.initial("1. Basics", 5) and chat_rows(conn, chat) == []
    assert busy_until(conn, chat) is None
    assert turn_rows(conn)[-1] == ("ok", {"via": "button", "button": "start_over", "mode": "learn"})
    today = conn.execute("SELECT tutor.begin_turn(gen_random_uuid(), NULL, '{}')").fetchone()[0]["today"]
    assert today == 101  # the 100 used up plus this probe: start_over doesn't count against the daily cap


def test_a_mastered_session_refuses_plain_turns_until_review(client, conn):
    state = {**learn.initial("1. Basics", 4), "phase": "mastered"}
    uid, chat = learn_chat(conn, state, history=True)
    with learn_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, "One more?")
    assert r.status_code == 409 and r.json() == {"error": learn.MASTERED}
    with learn_agent().override(model=tools_then([], "Quick review: why do token counts matter?")):
        r = turn(client, uid, chat, via="button", button="review")
    assert r.status_code == 200 and saved(conn, chat)["review"]
    assert r.json()["learn"]["next_action"] == "answer"


def test_learn_buttons_are_refused_in_plain_chats_and_end_quiz_in_learn(client, conn):
    from agents.tutor.tests.test_chats import new_chat

    plain = new_chat(conn, uid := user(conn))
    for button in ("just_tell_me", "harder", "easier", "review", "start_over"):
        r = turn(client, uid, plain, via="button", button=button)
        assert r.status_code == 409 and r.json() == {"error": "that button is only for Learn sessions"}, button
    _, chat = learn_chat(conn, question_open(), history=True)
    r = turn(client, uid, chat, via="button", button="end_quiz")
    assert r.status_code == 409 and r.json() == {"error": learn.QUIZ_ONLY}
    assert turn_rows(conn) == []


def test_a_failed_learn_turn_saves_no_state(client, conn):
    uid, chat = learn_chat(conn)

    def broken(_messages, _info):
        raise RuntimeError("model down")

    with learn_agent().override(model=FunctionModel(broken)):
        assert turn(client, uid, chat, "Let's begin.", via="starter").status_code == 502
    assert saved(conn, chat) == learn.initial("1. Basics", 4) and busy_until(conn, chat) is None


# --- round reviews ---

def finished_round(conn, results=("partial", "correct", "correct", "correct", "correct", "correct")
                   ) -> tuple[uuid.UUID, uuid.UUID]:
    """Five opening answers and a second try on the first (the third turn after a hint), saved with their
    conversation."""
    from datetime import UTC, datetime

    from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, UserPromptPart
    now = datetime(2026, 12, 27, tzinfo=UTC)
    s = learn.start_turn(learn.initial("1. Basics", 4), None, now)
    s, _ = learn.set_subskills(s, SUBSKILLS["subskills"], PDF_OUTLINE, 12)
    said = [("Let's begin.", "Five questions.\n\nQuestion 1?")]
    for i, r in enumerate(results, 1):
        if i == 3:
            s = learn.start_turn(s, "hint", now)
            said.append(("Give me a hint.", "Think smaller. What then?"))
        s = learn.start_turn(s, None, now)
        name = ["Tokens", "Tokens", "Sampling", "Attention", "Caching", "Sampling"][i - 1]
        s, msg = learn.record_check(s, [name], r, "diagnostic", 2, "misses why", 0)
        assert msg.startswith("Recorded"), msg
        said.append((f"Answer {i}", f"Noted.\n\nQuestion {i + 1}?"))
    uid, chat = learn_chat(conn, question_open(s))
    db.save_history(conn, chat, [m for a, b in said for m in (ModelRequest(parts=[UserPromptPart(a)]),
                                                              ModelResponse(parts=[TextPart(b)]))])
    return uid, chat


def reviewer(n=5, complete=False, prompts=None):
    from pydantic_ai.messages import ModelResponse, ToolCallPart

    def model(messages, info):
        if prompts is not None:
            prompts.append(messages[0].parts[-1].content)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"response": [
            {"answer": f"Real {i} [Book › 1. Basics › Tokens]", "missing": "You left out why.", "complete": complete}
            for i in range(1, n + 1)]})])
    return FunctionModel(model)


@pytest.fixture
def no_embedding(monkeypatch):
    from agents.tutor import ingest

    async def embed(_text):
        return [0.0] * 1535 + [1.0]
    monkeypatch.setattr(ingest, "embed_query", embed)


def test_a_round_review_is_free_and_saved_beside_an_unchanged_conversation(client, conn, no_embedding):
    from agents.tutor.learn_review import review_agent
    uid, chat = finished_round(conn)
    used_up(conn, uid)
    before, prompts = chat_rows(conn, chat), []
    with review_agent().override(model=reviewer(prompts=prompts)), learn_agent().override(model=FunctionModel(never)):
        r = turn(client, uid, chat, via="button", button="round_review")
        assert r.status_code == 200, r.text
        assert r.json()["reply"] == "" and r.json()["learn"]["question_open"]
        again = turn(client, uid, chat, via="button", button="round_review")
    assert again.status_code == 409 and again.json() == {"error": learn.NO_ROUND}
    assert chat_rows(conn, chat) == before and busy_until(conn, chat) is None
    (review,) = saved(conn, chat)["reviews"]
    assert [(i["question"], i["reply"]) for i in review["items"]] == [
        (f"Question {i}?", f"Answer {i}") for i in (1, 3, 4, 5, 6)]  # no second try, and no hint before the third
    assert review["items"][0] == {"question": "Question 1?", "reply": "Answer 1", "result": "partial", "raised": False,
                                  "answer": "Real 1 [Book › 1. Basics › Tokens]", "missing": "You left out why."}
    assert "1. Question: Question 1?" in prompts[0] and "one two three" in prompts[0]
    assert "2. Later" not in prompts[0]  # only this chapter's passages
    assert conn.execute("SELECT counted FROM activity_log WHERE meta->>'button' = 'round_review'").fetchall() == [
        (False,)]


def test_a_failed_review_changes_nothing_and_can_be_retried(client, conn, no_embedding):
    from agents.tutor.learn_review import review_agent
    uid, chat = finished_round(conn)
    before = saved(conn, chat)
    with review_agent().override(model=reviewer(n=6)):  # never one item per question
        assert turn(client, uid, chat, via="button", button="round_review").status_code == 502
    assert saved(conn, chat) == before and busy_until(conn, chat) is None
    with review_agent().override(model=reviewer(complete=True)):
        r = turn(client, uid, chat, via="button", button="round_review")
    assert r.status_code == 200 and saved(conn, chat)["checks"][0]["result"] == "correct"


def test_a_round_review_needs_a_finished_round_of_a_learn_chat(client, conn):
    uid, chat = learn_chat(conn, history=True)
    r = turn(client, uid, chat, via="button", button="round_review")
    assert r.status_code == 409 and r.json() == {"error": learn.NO_ROUND}


def test_a_reviewed_question_leaves_out_its_worked_example():
    from agents.tutor.learn_review import asked
    turns = [("Let's begin.", "Right.\n```example\nCase: C\n\n1. App: a\n```\nWhat happens here?"), ("It stops.", "Yes.")]
    assert asked(turns, 2) == ("What happens here?", "It stops.")


def test_the_session_notes_name_the_second_try_before_and_while_it_is_open():
    from datetime import UTC, datetime

    from agents.tutor.learn_agent import INSTRUCTIONS, LearnDeps, session_brief
    now = datetime(2026, 12, 31, tzinfo=UTC)
    s, _ = learn.set_subskills(learn.start_turn(learn.initial("1. Basics", 4), None, now), SUBSKILLS["subskills"],
                               PDF_OUTLINE, 12)
    s, _ = learn.record_check(s, ["Tokens"], "wrong", "diagnostic", 2, "misses why", None)
    ctx = stores.LearnContext(uuid.uuid4(), "Book", "pdf", "1. Basics", s, PDF_OUTLINE, 12)

    def brief(state) -> str:
        return session_brief(LearnDeps(None, uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), ctx, state))
    assert "Next, right away: a second try at Tokens, gap #1" in brief(s)
    assert "The open question is a second try at Tokens, gap #1" in brief(learn.start_turn(s, None, now))
    assert f"start with {learn.ROUND} questions" in INSTRUCTIONS


def test_the_instructions_carry_the_whole_skill_without_its_frontmatter():
    from agents.tutor.learn_agent import INSTRUCTIONS, SKILL
    assert SKILL.startswith("# Socratic Tutor") and "## Teaching loop" in SKILL and SKILL in INSTRUCTIONS
    assert "Trigger phrases" not in INSTRUCTIONS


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
