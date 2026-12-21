import asyncio
import logging

import psycopg

from agents.wip.chat_topic_clustering import config, worker
from agents.wip.chat_topic_clustering.ingest import Message, ingest
from agents.wip.chat_topic_clustering.queue import claim, complete, fail
from agents.wip.chat_topic_clustering.worker import run_once


def msg(text, cid="c1"):
    return Message(conversation_id=cid, user_id="u1", role="user", text=text)


async def stub_embed(texts):
    return [[0.1] * 1536 for _ in texts]


async def broken_embed(texts):
    raise RuntimeError("boom")


def job_row(conn):
    return conn.execute("SELECT status, version, run_at > now(), last_error FROM jobs").fetchone()


def test_run_once_embeds_and_completes(conn, data_dir):
    ingest(conn, msg("hi"))
    assert asyncio.run(run_once(conn, stub_embed)) is True
    assert conn.execute("SELECT embedding IS NOT NULL FROM conversations").fetchone() == (True,)
    assert job_row(conn)[0] == "done"


def test_message_during_embed_keeps_job_pending(conn, data_dir):
    ingest(conn, msg("hi"))
    job = claim(conn)
    ingest(conn, msg("more"))
    complete(conn, job, [0.1] * 1536)
    assert job_row(conn)[:2] == ("pending", 2)
    assert conn.execute("SELECT embedding FROM conversations").fetchone() == (None,)


def embedding(conn):
    return conn.execute("SELECT embedding FROM conversations").fetchone()[0].to_list()[0]


def test_stale_complete_does_not_overwrite_newer_embedding(conn, data_dir):
    ingest(conn, msg("hi"))
    v1 = claim(conn)
    ingest(conn, msg("more"))
    v2 = claim(conn)
    complete(conn, v2, [0.5] * 1536)
    complete(conn, v1, [0.25] * 1536)  # slower worker finishes last with the stale transcript
    assert embedding(conn) == 0.5
    assert job_row(conn)[:2] == ("done", 2)


def test_stale_fail_does_not_touch_job(conn, data_dir):
    ingest(conn, msg("hi"))
    v1 = claim(conn)
    ingest(conn, msg("more"))
    fail(conn, v1, "boom")
    assert job_row(conn) == ("pending", 2, False, None)


def test_db_error_in_fail_is_logged_not_raised(conn, data_dir, monkeypatch, caplog):
    def db_down(*_):
        raise psycopg.OperationalError("db down")

    monkeypatch.setattr(worker, "fail", db_down)
    ingest(conn, msg("hi"))
    with caplog.at_level(logging.ERROR):
        assert asyncio.run(run_once(conn, broken_embed)) is True
    assert "db down" in caplog.text


def test_failure_backs_off_then_fails(conn, data_dir):
    ingest(conn, msg("hi"))
    asyncio.run(run_once(conn, broken_embed))
    status, _, in_future, error = job_row(conn)
    assert (status, in_future) == ("pending", True)
    assert "boom" in error
    conn.execute("UPDATE jobs SET attempts = %s, run_at = now()", (config.MAX_ATTEMPTS - 1,))
    asyncio.run(run_once(conn, broken_embed))
    assert job_row(conn)[0] == "failed"
    assert claim(conn) is None


def test_long_transcript_truncated(conn, data_dir):
    seen = []

    async def spy(texts):
        seen.extend(texts)
        return await stub_embed(texts)

    ingest(conn, msg("x" * 30_000))
    asyncio.run(run_once(conn, spy))
    assert [len(t) for t in seen] == [config.EMBED_MAX_CHARS]


def test_run_once_empty_queue_returns_false(conn, data_dir):
    assert asyncio.run(run_once(conn, stub_embed)) is False


def test_dense_transcript_truncated_to_token_limit():
    import tiktoken

    rows = [{"role": "user", "text": "数据库查询失败 <|endoftext|> {\"k\": [1, 2, 3]} " * 2000}]
    text = worker.transcript_text(rows)
    assert len(tiktoken.get_encoding("cl100k_base").encode(text, disallowed_special=())) <= config.EMBED_MAX_TOKENS
