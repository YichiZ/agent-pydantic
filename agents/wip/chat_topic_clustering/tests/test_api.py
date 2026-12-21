from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from agents.wip.chat_topic_clustering import config
from agents.wip.chat_topic_clustering.api import create_app


def vec(i):
    v = [0.0] * 1536
    v[i] = 1.0
    return v


async def embed_a(texts):
    return [vec(0) for _ in texts]


def client(connect):
    return TestClient(create_app(connect, embed_a))


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_post_message_queues(conn, connect, data_dir):
    r = client(connect).post("/messages", json={"conversation_id": "c1", "user_id": "u1", "role": "user", "text": "hi"})
    assert r.status_code == 202
    assert r.json() == {"status": "queued"}
    assert conn.execute("SELECT conversation_id, status FROM jobs").fetchall() == [("c1", "pending")]


def test_bad_messages_rejected(conn, connect, data_dir):
    good = {"conversation_id": "c1", "user_id": "u1", "role": "user", "text": "hi"}
    missing = [{k: v for k, v in good.items() if k != key} for key in ("conversation_id", "user_id", "text")]
    bad = [
        {**good, "text": ""},
        {**good, "text": "x" * (config.MAX_TEXT_CHARS + 1)},
        {**good, "role": "system"},
        {**good, "user_id": ""},
        {**good, "user_id": "u" * 129},
        *missing,
    ]
    c = client(connect)
    for body in bad:
        assert c.post("/messages", json=body).status_code == 422
    assert list(data_dir.iterdir()) == []
    assert count(conn, "conversations") == 0
    assert count(conn, "jobs") == 0


def test_topics_sorted_by_size(conn, connect):
    conn.execute(
        "INSERT INTO clusters (id, topic, brands, sentiment, size) VALUES"
        " (1, 'small', '{}', 'neutral', 2), (2, 'big', '{Nike}', 'positive', 9)"
    )
    r = client(connect).get("/topics")
    assert r.status_code == 200
    assert r.json() == [
        {"cluster_id": 2, "topic": "big", "brands": ["Nike"], "sentiment": "positive", "size": 9},
        {"cluster_id": 1, "topic": "small", "brands": [], "sentiment": "neutral", "size": 2},
    ]


def test_search_returns_nearest(conn, connect):
    conn.execute("INSERT INTO clusters (id, topic, brands, sentiment, size) VALUES (7, 'shoes', '{}', 'neutral', 1)")
    conn.execute(
        "INSERT INTO conversations (id, preview, embedding, cluster_id) VALUES"
        " ('b', 'about b', %s, NULL), ('a', 'about a', %s, 7), ('none', 'no vec', NULL, NULL)",
        (str(vec(1)), str(vec(0))),
    )
    r = client(connect).get("/search", params={"q": "shoes"})
    assert r.status_code == 200
    rows = r.json()
    assert [x["conversation_id"] for x in rows] == ["a", "b"]
    assert rows[0]["topic"] == "shoes" and rows[0]["preview"] == "about a"
    assert rows[0]["distance"] < rows[1]["distance"]
    assert rows[1]["topic"] is None


def test_search_validates_params(conn, connect):
    c = client(connect)
    assert c.get("/search").status_code == 422
    assert c.get("/search", params={"q": ""}).status_code == 422
    assert c.get("/search", params={"q": "x", "limit": 0}).status_code == 422
    assert c.get("/search", params={"q": "x", "limit": 101}).status_code == 422
    assert c.get("/search", params={"q": "x" * 1001}).status_code == 422


def test_search_preview_capped(conn, connect):
    conn.execute("INSERT INTO conversations (id, preview, embedding) VALUES ('a', %s, %s)", ("x" * 2000, str(vec(0))))
    [row] = client(connect).get("/search", params={"q": "x"}).json()
    assert len(row["preview"]) == config.PREVIEW_CHARS


def test_concurrent_posts_all_land(conn, connect, data_dir):
    opened = []

    def tracking():
        opened.append(connect())
        return opened[-1]

    c = TestClient(create_app(tracking, embed_a))

    def send(t):
        for i in range(50):
            body = {"conversation_id": f"c{t}", "user_id": "u1", "role": "user", "text": f"m{i}"}
            assert c.post("/messages", json=body).status_code == 202

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(send, range(8)))
    counts = conn.execute("SELECT id, message_count FROM conversations ORDER BY id").fetchall()
    assert counts == [(f"c{t}", 50) for t in range(8)]
    assert conn.execute("SELECT count(*), min(version) FROM jobs").fetchone() == (8, 50)
    assert c.post("/messages", json={"conversation_id": "late", "user_id": "u1", "role": "user", "text": "x"}).status_code == 202
    assert count(conn, "jobs") == 9
    assert all(o.closed for o in opened)  # one connection per request, closed after it
