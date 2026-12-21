import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Literal

import psycopg
from pydantic import BaseModel, Field

from agents.wip.chat_topic_clustering import config


class Message(BaseModel):
    conversation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    user_id: str = Field(min_length=1, max_length=128)
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=config.MAX_TEXT_CHARS)
    ts: datetime | None = None


def _transcript_path(conversation_id: str) -> Path:
    # Hashed so ids differing only in case don't share a file on case-insensitive filesystems (APFS).
    return config.DATA_DIR / "conversations" / f"{hashlib.sha256(conversation_id.encode()).hexdigest()}.jsonl"


def ingest(conn: psycopg.Connection, msg: Message) -> None:
    path = _transcript_path(msg.conversation_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(msg.model_dump_json() + "\n")
    preview = msg.text if msg.role == "user" else None
    with conn.transaction():
        conn.execute(
            """INSERT INTO conversations (id, user_id, preview, message_count) VALUES (%s, %s, %s, 1)
               ON CONFLICT (id) DO UPDATE SET preview = COALESCE(conversations.preview, EXCLUDED.preview),
                 message_count = conversations.message_count + 1, updated_at = now()""",
            (msg.conversation_id, msg.user_id, preview),
        )
        conn.execute(
            """INSERT INTO jobs (conversation_id, status) VALUES (%s, 'pending')
               ON CONFLICT (conversation_id) DO UPDATE SET status = 'pending',
                 version = jobs.version + 1, attempts = 0, run_at = now()""",
            (msg.conversation_id,),
        )


def read_transcript(conversation_id: str) -> list[dict]:
    with _transcript_path(conversation_id).open(encoding="utf-8") as f:
        return [json.loads(line) for line in f]
