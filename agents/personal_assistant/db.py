"""SQLite storage for users and their tasks, in `assistant.db` next to this file."""

import json
import sqlite3
from pathlib import Path
from uuid import UUID, uuid4

db = sqlite3.connect(Path(__file__).with_name('assistant.db'), autocommit=True)
db.executescript("""
    PRAGMA foreign_keys = ON;  -- SQLite ignores foreign keys without this
    CREATE TABLE IF NOT EXISTS user (
        id TEXT PRIMARY KEY,  -- UUID
        name TEXT NOT NULL UNIQUE
    );
    CREATE TABLE IF NOT EXISTS task (
        id TEXT PRIMARY KEY NOT NULL,  -- UUID, made by the client
        userId TEXT NOT NULL REFERENCES user (id),
        transcript TEXT NOT NULL,  -- JSON
        status TEXT NOT NULL CHECK (status IN ('running', 'done'))
    );
""")


def get_or_create_user(name: str) -> str:
    """The id of the user with this name."""
    db.execute('INSERT INTO user (id, name) VALUES (?, ?) ON CONFLICT (name) DO NOTHING', [str(uuid4()), name])
    return db.execute('SELECT id FROM user WHERE name = ?', [name]).fetchone()[0]


def load_transcript(task_id: UUID) -> list[dict[str, str]]:
    """The task's messages so far; empty for a new task."""
    row = db.execute('SELECT transcript FROM task WHERE id = ?', [str(task_id)]).fetchone()
    return json.loads(row[0]) if row else []


def save_task(task_id: UUID, user_id: str, transcript: list[dict[str, str]], status: str) -> None:
    """Create the task, or update it if it exists."""
    db.execute(
        """INSERT INTO task (id, userId, transcript, status) VALUES (?, ?, ?, ?)
           ON CONFLICT (id) DO UPDATE SET transcript = excluded.transcript, status = excluded.status""",
        [str(task_id), user_id, json.dumps(transcript, ensure_ascii=False), status],
    )
