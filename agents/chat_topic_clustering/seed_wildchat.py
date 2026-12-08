import shutil
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from agents.chat_topic_clustering import config
from agents.chat_topic_clustering.ingest import Message, ingest

PARQUET = "train-00000-of-00014.parquet"
URL = f"https://huggingface.co/datasets/allenai/WildChat-1M/resolve/main/data/{PARQUET}"
COLUMNS = ["conversation_hash", "hashed_ip", "language", "toxic", "timestamp", "conversation"]


def download() -> Path:
    path = config.DATA_DIR / "raw" / PARQUET
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        print(f"downloading {URL}")
        with urllib.request.urlopen(URL, timeout=60) as resp, tmp.open("wb") as f:
            shutil.copyfileobj(resp, f)
        tmp.rename(path)
    return path


def _ts(value) -> datetime | None:
    """Aware UTC datetime; the parquet mixes tz-aware columns with naive ISO strings."""
    if value is None:
        return None
    dt = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _conversation(row: dict) -> list[Message]:
    turns = row["conversation"]
    msgs, row_ts = [], _ts(row["timestamp"])
    for i, turn in enumerate(turns):
        if not turn["content"]:
            continue
        # user turns carry no timestamp: borrow the next assistant reply's, else the row's;
        # never earlier than the previous turn, so the global sort keeps list order
        later = (_ts(t["timestamp"]) for t in turns[i:] if t["role"] == "assistant" and t["timestamp"])
        ts = next(later, row_ts)
        if ts is None:
            return []  # no timestamp anywhere: can't place it in replay order
        if msgs and ts < msgs[-1].ts:
            ts = msgs[-1].ts
        msgs.append(Message(conversation_id=row["conversation_hash"], user_id=row["hashed_ip"],
                            role=turn["role"], text=turn["content"][: config.MAX_TEXT_CHARS], ts=ts))
    return msgs


def wildchat_messages(table: pa.Table, limit: int) -> list[Message]:
    keep = pc.and_(pc.equal(table["language"], "English"), pc.invert(table["toxic"]))
    msgs = [m for r in table.filter(keep).slice(0, limit).to_pylist() for m in _conversation(r)]
    return sorted(msgs, key=lambda m: m.ts)  # stable: keeps list order within equal ts


def seed(conn: psycopg.Connection, limit: int) -> tuple[int, int]:
    msgs = wildchat_messages(pq.read_table(download(), columns=COLUMNS), limit)
    for m in msgs:
        ingest(conn, m)
    return len({m.conversation_id for m in msgs}), len(msgs)
