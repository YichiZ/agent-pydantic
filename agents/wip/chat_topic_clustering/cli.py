import argparse
import asyncio
from collections.abc import Sequence

from agents.wip.chat_topic_clustering import db


def api(_args) -> None:
    import uvicorn

    from agents.wip.chat_topic_clustering.api import create_app
    from agents.wip.chat_topic_clustering.models import embed_texts

    uvicorn.run(create_app(db.connect, embed_texts), host="127.0.0.1", port=8000)


def worker(_args) -> None:
    from agents.wip.chat_topic_clustering.models import embed_texts
    from agents.wip.chat_topic_clustering.worker import run_once

    async def loop() -> None:  # one event loop for the run: the cached model client binds to it
        conn = db.connect()
        while True:
            if not await run_once(conn, embed_texts):
                await asyncio.sleep(1)

    try:
        asyncio.run(loop())
    except KeyboardInterrupt:
        pass


def cluster(_args) -> None:
    from agents.wip.chat_topic_clustering.cluster import run_clustering
    from agents.wip.chat_topic_clustering.models import label_cluster

    print(f"clusters: {asyncio.run(run_clustering(db.connect(), label_cluster))}")


def seed_wildchat(args) -> None:
    from agents.wip.chat_topic_clustering.seed_wildchat import seed

    conversations, messages = seed(db.connect(), args.limit)
    print(f"ingested {messages} messages from {conversations} conversations")


def init_db(_args) -> None:
    db.init_db(db.connect())
    print("schema ready")


def requeue(_args) -> None:
    from agents.wip.chat_topic_clustering.queue import requeue

    print(f"requeued {requeue(db.connect())} jobs")


def reset_db(_args) -> None:
    db.reset_db(db.connect())
    print("schema reset")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents wip.chat_topic_clustering")
    sub = parser.add_subparsers(required=True)
    sub.add_parser("init-db", help="create missing tables (safe to re-run)").set_defaults(fn=init_db)
    sub.add_parser("reset-db", help="drop and recreate tables: DELETES ALL DATA and transcripts").set_defaults(
        fn=reset_db
    )
    sub.add_parser("api", help="serve the query API on 127.0.0.1:8000").set_defaults(fn=api)
    sub.add_parser("worker", help="embed queued conversations").set_defaults(fn=worker)
    sub.add_parser("requeue", help="retry jobs left running (Ctrl-C mid-embed) or failed (e.g. 429s)").set_defaults(
        fn=requeue
    )
    sub.add_parser("cluster", help="cluster embeddings and label clusters").set_defaults(fn=cluster)
    seed = sub.add_parser("seed-wildchat", help="ingest WildChat conversations")
    seed.add_argument("--limit", type=int, default=10_000, help="conversations to ingest")
    seed.set_defaults(fn=seed_wildchat)
    args = parser.parse_args(argv)
    args.fn(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
