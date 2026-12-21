from agents.wip.chat_topic_clustering import db
from agents.wip.chat_topic_clustering.ingest import Message, ingest
from agents.wip.chat_topic_clustering.queue import requeue


def test_reset_db_clears_rows_and_transcripts(conn, data_dir):
    ingest(conn, Message(conversation_id="c1", user_id="u1", role="user", text="hi"))
    (data_dir / "raw").mkdir()
    (data_dir / "raw" / "shard.parquet").write_text("x")

    db.reset_db(conn)

    assert conn.execute("SELECT count(*) FROM conversations").fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0
    assert not (data_dir / "conversations").exists()
    assert (data_dir / "raw" / "shard.parquet").exists()


def test_init_db_is_idempotent(conn, data_dir):
    ingest(conn, Message(conversation_id="c1", user_id="u1", role="user", text="hi"))
    db.init_db(conn)
    assert conn.execute("SELECT count(*) FROM conversations").fetchone()[0] == 1


def test_requeue_resets_running_and_failed(conn, data_dir):
    for cid in ("run", "bad", "done", "wait"):
        ingest(conn, Message(conversation_id=cid, user_id="u1", role="user", text="hi"))
    conn.execute("""UPDATE jobs SET attempts = 5, run_at = now() + interval '1 hour',
                      status = CASE conversation_id WHEN 'run' THEN 'running' WHEN 'bad' THEN 'failed'
                                                    WHEN 'done' THEN 'done' ELSE 'pending' END""")
    assert requeue(conn) == 2
    rows = conn.execute("SELECT conversation_id, status, attempts, run_at <= now() FROM jobs ORDER BY 1").fetchall()
    assert rows == [("bad", "pending", 0, True), ("done", "done", 5, False),
                    ("run", "pending", 0, True), ("wait", "pending", 5, False)]
