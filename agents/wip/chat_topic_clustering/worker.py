import logging
from collections.abc import Awaitable, Callable
from functools import cache

import psycopg
import tiktoken

from agents.wip.chat_topic_clustering import config
from agents.wip.chat_topic_clustering.ingest import read_transcript
from agents.wip.chat_topic_clustering.queue import claim, complete, fail

log = logging.getLogger(__name__)
EmbedFn = Callable[[list[str]], Awaitable[list[list[float]]]]


@cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")  # text-embedding-3-small's tokenizer


def transcript_text(rows: list[dict]) -> str:
    text = "\n".join(f"{r['role']}: {r['text']}" for r in rows)[: config.EMBED_MAX_CHARS]
    # CJK, code and JSON pack far more tokens per char, so cut by tokens too.
    tokens = _encoding().encode(text, disallowed_special=())
    return _encoding().decode(tokens[: config.EMBED_MAX_TOKENS])


async def run_once(conn: psycopg.Connection, embed: EmbedFn) -> bool:
    job = claim(conn)
    if job is None:
        return False
    try:
        [vector] = await embed([transcript_text(read_transcript(job.conversation_id))])
        complete(conn, job, vector)
    except Exception as e:
        try:
            fail(conn, job, repr(e))
        except Exception:  # e.g. DB restart: keep the worker alive; `requeue` recovers the job
            log.exception("could not record failure for %s (cause: %r)", job.conversation_id, e)
    return True
