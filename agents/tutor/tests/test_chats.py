import json
import os
import subprocess
import sys
import uuid
from contextlib import contextmanager

import psycopg
import pytest
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agents.tutor import db
from agents.tutor.tests.conftest import project, source_id, user


def new_chat(conn, uid: uuid.UUID) -> uuid.UUID:
    """A chat in the user's own project "Test" (a@test's holds source "Book"): claim_chat serves no other (§4.3)."""
    source_id(conn)
    row = conn.execute("SELECT id FROM projects WHERE user_id = %s AND name = 'Test'", (uid,)).fetchone()
    pid = row[0] if row else db.create_project(conn, "Test", uid)
    return conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'T') RETURNING id",
                        (uid, pid)).fetchone()[0]


def attempt(conn, uid: uuid.UUID, chat_id: uuid.UUID | None) -> None:
    db.record_attempt(conn, uid, chat_id, source_id(conn), "1", "Ch 1", "q", "a", 1, "f")


@contextmanager
def as_user(conn, uid: uuid.UUID):
    """The browser's view: role `authenticated` with a JWT for uid, rolled back afterwards."""
    with conn.transaction(force_rollback=True):
        conn.execute("SET LOCAL ROLE authenticated")
        conn.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": str(uid)}),))
        yield


def two_turn_history():
    def model(messages, info):
        last = messages[-1].parts[-1]
        if last.part_kind == "user-prompt" and last.content == "Q1":
            return ModelResponse(parts=[ToolCallPart("look", {})])
        return ModelResponse(parts=[TextPart("A1" if last.part_kind == "tool-return" else "A2")])

    agent = Agent(FunctionModel(model))

    @agent.tool_plain
    def look() -> str:
        return "tool output"

    first = agent.run_sync("Q1")
    return agent.run_sync("Q2", message_history=first.all_messages()).all_messages()


def test_history_json_shape_is_pinned():
    # the view below reads these names; a Pydantic AI upgrade that renames them must fail here
    dumped = json.loads(ModelMessagesTypeAdapter.dump_json(two_turn_history()))
    assert [(m["kind"], [(p["part_kind"], p.get("content")) for p in m["parts"]]) for m in dumped] == [
        ("request", [("user-prompt", "Q1")]),
        ("response", [("tool-call", None)]),
        ("request", [("tool-return", "tool output")]),
        ("response", [("text", "A1")]),
        ("request", [("user-prompt", "Q2")]),
        ("response", [("text", "A2")]),
    ]


def test_chat_messages_view_extracts_text(conn):
    chat = new_chat(conn, user(conn))
    db.save_history(conn, chat, two_turn_history())
    rows = conn.execute("SELECT role, text FROM chat_messages WHERE chat_id = %s ORDER BY ord", (chat,)).fetchall()
    assert rows == [("user", "Q1"), ("assistant", "A1"), ("user", "Q2"), ("assistant", "A2")]


def test_claim_chat_round_trips_checks_owner_and_refuses_while_busy(conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    chat = new_chat(conn, a)
    history = two_turn_history()
    db.save_history(conn, chat, history)
    assert db.claim_chat(conn, chat, b) is None
    assert db.claim_chat(conn, uuid.uuid4(), a) is None
    claim = db.claim_chat(conn, chat, a)
    loaded = claim.chat
    assert (loaded.id, loaded.user_id, loaded.title) == (chat, a, "T")
    assert ModelMessagesTypeAdapter.dump_python(loaded.history) == ModelMessagesTypeAdapter.dump_python(history)
    assert db.claim_chat(conn, chat, a) == db.BUSY  # claimed until about 150 s from now
    assert db.claim_chat(conn, chat, b) is None  # someone else's chat stays invisible, busy or not
    db.release_chat(conn, claim)
    assert db.claim_chat(conn, chat, a) not in (None, db.BUSY)


def test_release_only_lets_go_of_its_own_claim(conn):
    chat = new_chat(conn, a := user(conn))
    old = db.claim_chat(conn, chat, a)
    conn.execute("UPDATE chats SET busy_until = now() - interval '1 second' WHERE id = %s", (chat,))  # expired
    new = db.claim_chat(conn, chat, a)
    db.release_chat(conn, old)  # the crashed turn's late release must not free the new claim
    assert db.claim_chat(conn, chat, a) == db.BUSY
    db.release_chat(conn, new)
    assert db.claim_chat(conn, chat, a) not in (None, db.BUSY)


def test_save_history_bumps_updated_at(conn):
    chat = new_chat(conn, user(conn))
    conn.execute("UPDATE chats SET updated_at = now() - interval '1 day' WHERE id = %s", (chat,))
    db.save_history(conn, chat, [])
    assert conn.execute("SELECT updated_at > now() - interval '1 minute' FROM chats WHERE id = %s",
                        (chat,)).fetchone()[0]


def test_rls_hides_other_users_rows(conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    chat = new_chat(conn, a)
    db.save_history(conn, chat, two_turn_history())
    attempt(conn, a, chat)
    with as_user(conn, b):
        for table in ("chats", "chat_messages", "attempts"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 0  # a's project
        assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 0  # in a's project
    with as_user(conn, a):  # the owner does see them
        assert conn.execute("SELECT count(*) FROM projects").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM sources").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM chat_messages").fetchone()[0] == 4
        assert conn.execute("SELECT count(*) FROM attempts").fetchone()[0] == 1
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT count(*) FROM chunks")


def test_browser_has_no_access_to_activity_log(conn):
    assert conn.execute("SELECT relrowsecurity FROM pg_class WHERE oid = 'tutor.activity_log'::regclass").fetchone()[0]
    for role in ("anon", "authenticated"):
        for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            assert not conn.execute("SELECT has_table_privilege(%s, 'tutor.activity_log', %s)",
                                    (role, priv)).fetchone()[0]


def test_browser_cannot_write_history(conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    pid = project(conn, "B's", "b@test")
    own = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'T') RETURNING id",
                       (b, pid)).fetchone()[0]
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE chats SET history = '[{}]' WHERE id = %s", (own,))
    with as_user(conn, b):  # renaming is allowed
        assert conn.execute("UPDATE chats SET title = 'New' WHERE id = %s", (own,)).rowcount == 1
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'x')", (a, pid))
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        conn.execute("INSERT INTO chats (user_id, project_id, title, history) VALUES (%s, %s, 'x', '[{}]')", (b, pid))
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        # a forged open question would unlock the free quiz buttons
        conn.execute("INSERT INTO chats (user_id, project_id, title, turn_state) VALUES (%s, %s, 'x', "
                     "'{\"mode\": \"quiz_question\"}')", (b, pid))
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE chats SET turn_state = '{}' WHERE id = %s", (own,))
    with as_user(conn, b):  # a fresh chat of one's own is allowed
        conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'x')", (b, pid))
    with as_user(conn, b), pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("INSERT INTO attempts (user_id, source_id, section_key, section_path, question, user_answer, "
                     "score, feedback) VALUES (%s, %s, '1', '1', 'q', 'a', 1, 'f')", (b, source_id(conn)))


def test_deleting_chat_keeps_attempts(conn):
    a = user(conn)
    chat = new_chat(conn, a)
    attempt(conn, a, chat)
    conn.execute("DELETE FROM chats WHERE id = %s", (chat,))
    assert conn.execute("SELECT chat_id FROM attempts").fetchall() == [(None,)]


def test_migrate_adds_columns_to_old_attempts(conn):
    # live Supabase has an attempts table from before user_id/chat_id; CREATE TABLE IF NOT EXISTS would skip it
    conn.execute("DROP SCHEMA tutor CASCADE")
    conn.execute("CREATE SCHEMA tutor")
    conn.execute(
        "CREATE TABLE projects (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), name text NOT NULL UNIQUE, "
        "created_at timestamptz NOT NULL DEFAULT now());"
        "CREATE TABLE sources (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "
        "project_id uuid NOT NULL REFERENCES projects ON DELETE CASCADE, name text NOT NULL, kind text NOT NULL, "
        "origin text NOT NULL, ingested_at timestamptz NOT NULL DEFAULT now());"
        "CREATE TABLE attempts (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), "
        "source_id uuid NOT NULL REFERENCES sources ON DELETE CASCADE, section_key text NOT NULL, "
        "section_path text NOT NULL, asked_at timestamptz NOT NULL DEFAULT clock_timestamp(), question text NOT NULL, "
        "user_answer text NOT NULL, score smallint NOT NULL, feedback text NOT NULL)")
    db.migrate(conn)
    db.migrate(conn)  # and re-runnable
    cols = dict(conn.execute("SELECT column_name, is_nullable FROM information_schema.columns "
                             "WHERE table_schema = 'tutor' AND table_name = 'attempts'").fetchall())
    assert (cols["user_id"], cols["chat_id"]) == ("NO", "YES")
    fks = conn.execute("SELECT count(*) FROM pg_constraint WHERE conrelid = 'tutor.attempts'::regclass "
                       "AND contype = 'f'").fetchone()[0]
    assert fks == 3  # source_id, user_id, chat_id


def test_judge_model_ignores_tutor_chat_model():
    code = "from agents.tutor import judge; print(judge.JUDGE_MODEL)"
    env = {**os.environ, "TUTOR_CHAT_MODEL": "openai:x"}
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True).stdout
    assert out.strip() == "openai-codex:gpt-6.1-terra"


def test_append_history_is_optimistic_and_checks_owner(conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    chat = new_chat(conn, a)
    history = two_turn_history()
    first, second = history[:4], history[4:]
    assert db.append_history(conn, chat, a, 0, first)
    assert not db.append_history(conn, chat, a, 0, second)  # someone else saved since we loaded: nothing changes
    assert not db.append_history(conn, chat, b, 4, second)  # not b's chat
    assert db.append_history(conn, chat, a, 4, second)
    loaded = db.claim_chat(conn, chat, a).chat
    assert ModelMessagesTypeAdapter.dump_python(loaded.history) == ModelMessagesTypeAdapter.dump_python(history)
