import pytest
from pydantic import ValidationError

from agents.wip.chat_topic_clustering.ingest import Message, ingest, read_transcript


def msg(text, role="user", cid="c1"):
    return Message(conversation_id=cid, user_id="u1", role=role, text=text)


def test_ingest_appends_transcript(conn, data_dir):
    ingest(conn, msg("hi"))
    ingest(conn, msg("hello", role="assistant"))
    assert [(m["role"], m["text"]) for m in read_transcript("c1")] == [("user", "hi"), ("assistant", "hello")]


def test_ingest_coalesces_jobs(conn, data_dir):
    for t in ("a", "b", "c"):
        ingest(conn, msg(t))
    rows = conn.execute("SELECT version, status FROM jobs").fetchall()
    assert rows == [(3, "pending")]
    assert conn.execute("SELECT message_count FROM conversations").fetchone() == (3,)


def test_preview_is_first_user_message(conn, data_dir):
    ingest(conn, msg("how can I help?", role="assistant"))
    ingest(conn, msg("nike shoes"))
    ingest(conn, msg("adidas too"))
    assert conn.execute("SELECT preview FROM conversations").fetchone() == ("nike shoes",)


def test_conversation_id_rejects_path_traversal(data_dir):
    with pytest.raises(ValidationError):
        msg("hi", cid="../x")
    assert list(data_dir.rglob("*")) == []


def test_ids_differing_only_in_case_keep_separate_transcripts(conn, data_dir):
    ingest(conn, msg("upper", cid="Abc"))
    ingest(conn, msg("lower", cid="abc"))
    assert [m["text"] for m in read_transcript("Abc")] == ["upper"]
    assert [m["text"] for m in read_transcript("abc")] == ["lower"]
