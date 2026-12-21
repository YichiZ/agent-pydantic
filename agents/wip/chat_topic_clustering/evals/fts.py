"""Experiment: a Postgres full-text index over each conversation, for keyword and hybrid search.

    uv run python -m agents.wip.chat_topic_clustering.evals.fts

Adds conversations.fts (tsvector, English config) with a GIN index and fills it where it is NULL, from the same
transcript text the embedding sees. Then compare with `evals.run --index keyword` or `--index hybrid`.
"""

from collections.abc import Sequence

from agents.wip.chat_topic_clustering import db
from agents.wip.chat_topic_clustering.ingest import read_transcript
from agents.wip.chat_topic_clustering.worker import transcript_text

BATCH = 500


def backfill() -> int:
    done = 0
    with db.connect() as conn:
        conn.execute("ALTER TABLE conversations ADD COLUMN IF NOT EXISTS fts tsvector")
        conn.execute("CREATE INDEX IF NOT EXISTS conversations_fts ON conversations USING gin (fts)")
        while ids := [r[0] for r in conn.execute(
            "SELECT id FROM conversations WHERE fts IS NULL AND embedding IS NOT NULL LIMIT %s", (BATCH,)
        )]:
            with conn.transaction():
                for cid in ids:
                    text = transcript_text(read_transcript(cid))
                    conn.execute("UPDATE conversations SET fts = to_tsvector('english', %s) WHERE id = %s", (text, cid))
            done += len(ids)
            print(done, flush=True)
    return done


def main(argv: Sequence[str] | None = None) -> int:
    print(f"indexed {backfill()} conversations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
