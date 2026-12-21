"""Experiment: embed each conversation's first user message on its own, next to the whole-transcript embedding.

    uv run --env-file <main checkout>/.env python -m agents.wip.chat_topic_clustering.evals.first_message

Adds conversations.first_embedding if missing and fills it where it is NULL. Then compare with
`evals.run --index first` or `--index both`.
"""

import asyncio
from collections.abc import Sequence

from agents.wip.chat_topic_clustering import db
from agents.wip.chat_topic_clustering.models import embed_texts
from agents.wip.chat_topic_clustering.worker import transcript_text

BATCH = 100


async def backfill() -> int:
    done = 0
    with db.connect() as conn:
        conn.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS first_embedding vector(1536)")
        while rows := conn.execute(
            "SELECT id, preview FROM conversations WHERE first_embedding IS NULL AND preview IS NOT NULL LIMIT %s",
            (BATCH,),
        ).fetchall():
            # same text shape and token cap as the transcript embedding, just one turn
            vectors = await embed_texts([transcript_text([{"role": "user", "text": p}]) for _, p in rows])
            with conn.transaction():
                for (cid, _), v in zip(rows, vectors):
                    conn.execute("UPDATE conversations SET first_embedding = %s WHERE id = %s", (v, cid))
            done += len(rows)
            print(done, flush=True)
    return done


def main(argv: Sequence[str] | None = None) -> int:
    print(f"embedded {asyncio.run(backfill())} first messages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
