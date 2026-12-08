from datetime import datetime, timezone

import pyarrow as pa

from agents.chat_topic_clustering.seed_wildchat import wildchat_messages


def row(h, lang, toxic, ts, turns):
    conv = [{"content": c, "role": r, "timestamp": t} for r, c, t in turns]
    return {"conversation_hash": h, "hashed_ip": f"ip-{h}", "language": lang, "toxic": toxic,
            "timestamp": ts, "conversation": conv}


def test_wildchat_filters_and_orders():
    table = pa.Table.from_pylist([
        row("fr", "French", False, "2023-01-01T00:00:00", [("user", "bonjour", None)]),
        row("tox", "English", True, "2023-01-01T00:00:00", [("user", "bad", None)]),
        row("late", "English", False, "2023-05-01T00:00:00",
            [("user", "hi", None), ("assistant", "hello", "2023-05-01T00:00:05"), ("user", "", None)]),
        row("early", "English", False, "2023-02-01T00:00:00",
            [("user", "q1", None), ("assistant", "a1", "2023-02-01T00:00:09"), ("user", "q2", None)]),
    ])
    msgs = wildchat_messages(table, limit=10)
    assert [(m.conversation_id, m.role, m.text) for m in msgs] == [
        ("early", "user", "q1"), ("early", "assistant", "a1"), ("early", "user", "q2"),
        ("late", "user", "hi"), ("late", "assistant", "hello"),
    ]
    assert msgs[0].ts == datetime(2023, 2, 1, 0, 0, 9, tzinfo=timezone.utc)  # next assistant turn
    # no later assistant: row ts, clamped to the previous turn so order holds
    assert msgs[2].ts == datetime(2023, 2, 1, 0, 0, 9, tzinfo=timezone.utc)
    assert all(m.user_id == f"ip-{m.conversation_id}" for m in msgs)
    assert [(m.conversation_id, m.text) for m in wildchat_messages(table, limit=1)] == [("late", "hi"), ("late", "hello")]


def test_mixed_naive_and_aware_timestamps():
    aware = datetime(2023, 3, 1, tzinfo=timezone.utc)
    table = pa.Table.from_pylist([
        row("a", "English", False, aware,
            [("user", "q1", None), ("assistant", "a1", "2023-03-01T00:00:05"), ("user", "q2", None)]),
        row("b", "English", False, aware, [("user", "only", None)]),
    ])
    msgs = wildchat_messages(table, limit=10)
    assert [m.text for m in msgs] == ["only", "q1", "a1", "q2"]
    assert all(m.ts.tzinfo is not None for m in msgs)


def test_conversation_without_any_timestamp_is_skipped():
    table = pa.Table.from_pylist([
        row("none", "English", False, None, [("user", "lost", None)]),
        row("ok", "English", False, "2023-01-01T00:00:00", [("user", "kept", None)]),
    ])
    assert [m.text for m in wildchat_messages(table, limit=10)] == ["kept"]


def test_oversized_turn_clipped_not_rejected():
    from agents.chat_topic_clustering import config

    big = "x" * (config.MAX_TEXT_CHARS + 10)
    table = pa.Table.from_pylist([row("big", "English", False, "2023-01-01T00:00:00", [("user", big, None)])])
    [m] = wildchat_messages(table, limit=10)
    assert len(m.text) == config.MAX_TEXT_CHARS
