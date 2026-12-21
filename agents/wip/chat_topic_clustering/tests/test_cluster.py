import asyncio

import numpy as np
import pytest

from agents.wip.chat_topic_clustering import cluster, config
from agents.wip.chat_topic_clustering.cluster import run_clustering
from agents.wip.chat_topic_clustering.models import ClusterLabel


def stub_label():
    calls = []

    async def label(samples):
        calls.append(samples)
        return ClusterLabel(topic=f"t{len(calls)}", brands=[], sentiment="neutral")

    return label, calls


def insert(conn, cid, vec, preview="p"):
    conn.execute("INSERT INTO conversations (id, preview, embedding) VALUES (%s, %s, %s)", (cid, preview, None if vec is None else np.array(vec)))


def basis(i, noise=0.0):
    v = np.zeros(1536)
    v[i] = 1.0
    v[3] = noise
    return v


def test_clusters_two_obvious_groups(conn):
    for n in range(3):
        insert(conn, f"a{n}", basis(0, n * 0.01))
        insert(conn, f"b{n}", basis(1, n * 0.01), preview=None if n == 0 else "p")
    insert(conn, "unembedded", None)
    conn.execute("UPDATE conversations SET cluster_id = 99 WHERE id = 'unembedded'")
    label, calls = stub_label()
    assert asyncio.run(run_clustering(conn, label, k=2)) == 2
    assert sorted(r[0] for r in conn.execute("SELECT size FROM clusters")) == [3, 3]
    ids = dict(conn.execute("SELECT id, cluster_id FROM conversations").fetchall())
    assert ids["a0"] == ids["a1"] == ids["a2"] != ids["b0"] == ids["b1"] == ids["b2"]
    assert ids["unembedded"] is None
    assert len(calls) == 2
    assert all(None not in s and s for s in calls)


def test_k_capped_by_conversation_count(conn):
    for n in range(3):
        insert(conn, f"c{n}", basis(n))
    label, _ = stub_label()
    assert asyncio.run(run_clustering(conn, label, k=40)) == 3


def test_no_embeddings_is_noop(conn):
    insert(conn, "x", None)
    label, calls = stub_label()
    assert asyncio.run(run_clustering(conn, label)) == 0
    assert calls == []


def no_sleep(monkeypatch):
    slept = []

    async def fake(seconds):
        slept.append(seconds)

    monkeypatch.setattr(cluster, "_sleep", fake)
    return slept


def test_label_retries_transient_failure(conn, monkeypatch):
    slept = no_sleep(monkeypatch)
    insert(conn, "a", basis(0))
    calls = []

    async def flaky(samples):
        calls.append(samples)
        if len(calls) == 1:
            raise RuntimeError("429")
        return ClusterLabel(topic="ok", brands=[], sentiment="neutral")

    assert asyncio.run(run_clustering(conn, flaky, k=1)) == 1
    assert len(calls) == 2
    assert slept == [1]
    assert conn.execute("SELECT topic FROM clusters").fetchone() == ("ok",)


def test_label_retries_exhausted_keeps_old_clusters(conn, monkeypatch):
    no_sleep(monkeypatch)
    insert(conn, "a", basis(0))
    label, _ = stub_label()
    asyncio.run(run_clustering(conn, label, k=1))

    async def broken(samples):
        raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        asyncio.run(run_clustering(conn, broken, k=1))
    assert conn.execute("SELECT topic FROM clusters").fetchone() == ("t1",)


def test_label_concurrency_capped(conn):
    for n in range(6):
        insert(conn, f"c{n}", basis(n))
    in_flight = peak = 0

    async def slow(samples):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return ClusterLabel(topic="t", brands=[], sentiment="neutral")

    assert asyncio.run(run_clustering(conn, slow, k=6)) == 6
    assert peak <= config.LABEL_CONCURRENCY


def test_empty_samples_skip_label(conn):
    insert(conn, "a", basis(0))
    insert(conn, "b", basis(1), preview=None)
    label, calls = stub_label()
    asyncio.run(run_clustering(conn, label, k=2))
    assert calls == [["p"]]
    topics = dict(conn.execute("SELECT c.id, cl.topic FROM conversations c JOIN clusters cl ON cl.id = c.cluster_id").fetchall())
    assert topics["b"] == "(no user text)"


def test_samples_are_previews_nearest_centroid_and_capped(conn):
    for name, noise in [("far-", -1.0), ("near-", -0.1), ("center", 0.0), ("near+", 0.1), ("far+", 1.0)]:
        insert(conn, name, basis(0, noise), preview=name * 200 if name == "center" else name)
    label, calls = stub_label()
    asyncio.run(run_clustering(conn, label, k=1, samples_per_cluster=3))
    [samples] = calls
    assert samples[0] == ("center" * 200)[: config.PREVIEW_CHARS]
    assert sorted(samples[1:]) == ["near+", "near-"]
