from dataclasses import dataclass

import psycopg

from agents.wip.chat_topic_clustering import config


@dataclass(frozen=True)
class Job:
    conversation_id: str
    version: int
    attempts: int


# ponytail: a worker that dies mid-job leaves it 'running' forever; add a visibility timeout if that matters.
def claim(conn: psycopg.Connection) -> Job | None:
    row = conn.execute(
        """UPDATE jobs SET status = 'running', attempts = attempts + 1
           WHERE conversation_id = (SELECT conversation_id FROM jobs WHERE status = 'pending' AND run_at <= now()
                                    ORDER BY run_at FOR UPDATE SKIP LOCKED LIMIT 1)
           RETURNING conversation_id, version, attempts"""
    ).fetchone()
    return Job(*row) if row else None


def complete(conn: psycopg.Connection, job: Job, embedding: list[float]) -> None:
    """Writes the embedding only if the job is still at the claimed version; a stale result is dropped."""
    with conn.transaction():
        current = conn.execute(
            "UPDATE jobs SET status = 'done' WHERE conversation_id = %s AND version = %s RETURNING 1",
            (job.conversation_id, job.version),
        ).fetchone()
        if current:
            conn.execute("UPDATE conversations SET embedding = %s WHERE id = %s", (embedding, job.conversation_id))


def fail(conn: psycopg.Connection, job: Job, error: str) -> None:
    conn.execute(
        """UPDATE jobs SET last_error = %s,
             status = CASE WHEN attempts >= %s THEN 'failed' ELSE 'pending' END,
             run_at = now() + make_interval(secs => power(2, attempts))
           WHERE conversation_id = %s AND version = %s""",
        (error, config.MAX_ATTEMPTS, job.conversation_id, job.version),
    )


def requeue(conn: psycopg.Connection) -> int:
    """Retry stranded ('running' after a crash/Ctrl-C) and exhausted ('failed') jobs now."""
    cur = conn.execute(
        "UPDATE jobs SET status = 'pending', attempts = 0, run_at = now() WHERE status IN ('running', 'failed')"
    )
    return cur.rowcount
