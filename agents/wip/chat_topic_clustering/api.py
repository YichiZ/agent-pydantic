from collections.abc import Callable, Iterator
from typing import Annotated

import anyio.from_thread
import numpy as np
import psycopg
from fastapi import Depends, FastAPI, Query

from agents.wip.chat_topic_clustering import config
from agents.wip.chat_topic_clustering.ingest import Message, ingest
from agents.wip.chat_topic_clustering.worker import EmbedFn


def create_app(connect: Callable[[], psycopg.Connection], embed: EmbedFn) -> FastAPI:
    """connect opens a new connection; each request gets its own and closes it after."""
    app = FastAPI()

    # ponytail: a connection per request (~ms to open); use psycopg_pool if request rate makes that matter
    def get_conn() -> Iterator[psycopg.Connection]:
        with connect() as conn:
            yield conn

    Conn = Annotated[psycopg.Connection, Depends(get_conn)]

    # Plain `def` handlers: FastAPI runs them in its threadpool, so sync DB calls never block the event loop.
    @app.post("/messages", status_code=202)
    def post_message(msg: Message, conn: Conn) -> dict:
        ingest(conn, msg)
        return {"status": "queued"}

    @app.get("/topics")
    def topics(conn: Conn) -> list[dict]:
        rows = conn.execute("SELECT id, topic, brands, sentiment, size FROM clusters ORDER BY size DESC")
        keys = ("cluster_id", "topic", "brands", "sentiment", "size")
        return [dict(zip(keys, r)) for r in rows]

    @app.get("/search")
    def search(
        conn: Conn, q: Annotated[str, Query(min_length=1, max_length=1000)], limit: Annotated[int, Query(ge=1, le=100)] = 20
    ) -> list[dict]:
        [qv] = anyio.from_thread.run(embed, [q])  # async embedder on the app's event loop
        return nearest(conn, qv, limit)

    return app


def nearest(conn: psycopg.Connection, vector: list[float], limit: int) -> list[dict]:
    """The conversations closest to vector by cosine distance, nearest first. /search and the search eval use it."""
    rows = conn.execute(
        """SELECT c.id, k.topic, left(c.preview, %s), c.embedding <=> %s AS distance FROM conversations c
           LEFT JOIN clusters k ON k.id = c.cluster_id WHERE c.embedding IS NOT NULL
           ORDER BY distance LIMIT %s""",
        (config.PREVIEW_CHARS, np.array(vector), limit),
    )
    keys = ("conversation_id", "topic", "preview", "distance")
    return [dict(zip(keys, r)) for r in rows]
