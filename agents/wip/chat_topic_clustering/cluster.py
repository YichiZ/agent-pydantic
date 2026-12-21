import asyncio
from collections.abc import Awaitable, Callable

import numpy as np
from sklearn.cluster import KMeans

from agents.wip.chat_topic_clustering import config
from agents.wip.chat_topic_clustering.config import CLUSTER_K
from agents.wip.chat_topic_clustering.models import ClusterLabel

LabelFn = Callable[[list[str]], Awaitable[ClusterLabel]]
NO_TEXT = ClusterLabel(topic="(no user text)", brands=[], sentiment="neutral")
_sleep = asyncio.sleep  # patched in tests


async def _label_with_retry(label: LabelFn, samples: list[str], limit: asyncio.Semaphore) -> ClusterLabel:
    if not samples:
        return NO_TEXT
    async with limit:
        for attempt in range(config.MAX_ATTEMPTS):
            try:
                return await label(samples)
            except Exception:
                if attempt == config.MAX_ATTEMPTS - 1:
                    raise
                await _sleep(2**attempt)


# ponytail: full re-cluster each run, fine to ~100k conversations; upgrade: assign new ones to nearest centroid.
async def run_clustering(conn, label: LabelFn, k: int = CLUSTER_K, samples_per_cluster: int = 5) -> int:
    rows = conn.execute("SELECT id, preview, embedding FROM conversations WHERE embedding IS NOT NULL ORDER BY id").fetchall()
    if not rows:
        return 0
    ids, previews, vecs = zip(*rows)
    x = np.stack([v.to_numpy() for v in vecs])
    km = KMeans(n_clusters=min(k, len(rows)), n_init="auto", random_state=0).fit(x)
    distances = km.transform(x)
    cluster_ids = sorted(set(km.labels_.tolist()))  # duplicate points can leave a cluster empty
    samples = [
        [previews[i][: config.PREVIEW_CHARS] for i in np.argsort(distances[:, c]) if km.labels_[i] == c and previews[i] is not None][:samples_per_cluster]
        for c in cluster_ids
    ]
    limit = asyncio.Semaphore(config.LABEL_CONCURRENCY)
    # Labels before the transaction: a failed run leaves the previous clusters intact.
    labels = await asyncio.gather(*(_label_with_retry(label, s, limit) for s in samples))
    with conn.transaction():
        conn.execute("DELETE FROM clusters")
        conn.execute("UPDATE conversations SET cluster_id = NULL WHERE cluster_id IS NOT NULL")
        for c, lab in zip(cluster_ids, labels):
            conn.execute(
                "INSERT INTO clusters (id, topic, brands, sentiment, size, centroid) VALUES (%s, %s, %s, %s, %s, %s)",
                (c, lab.topic, lab.brands, lab.sentiment, int((km.labels_ == c).sum()), km.cluster_centers_[c]),
            )
        with conn.cursor() as cur:
            cur.executemany(
                "UPDATE conversations SET cluster_id = %s WHERE id = %s",
                [(int(c), i) for i, c in zip(ids, km.labels_)],
            )
    return len(cluster_ids)
