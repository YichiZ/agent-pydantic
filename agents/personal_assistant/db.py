"""SQLite storage for users and their tasks, in `assistant.db` next to this file."""

import json
import sqlite3
from pathlib import Path
from uuid import uuid4

db = sqlite3.connect(Path(__file__).with_name('assistant.db'), autocommit=True)
db.executescript("""
    PRAGMA foreign_keys = ON;  -- SQLite ignores foreign keys without this
    CREATE TABLE IF NOT EXISTS user (
        id TEXT PRIMARY KEY,  -- UUID
        name TEXT NOT NULL UNIQUE
    );
    CREATE TABLE IF NOT EXISTS task (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        userId TEXT NOT NULL REFERENCES user (id),
        transcript TEXT NOT NULL,  -- JSON
        status TEXT NOT NULL CHECK (status IN ('running', 'done'))
    );
""")


def get_or_create_user(name: str) -> str:
    """The id of the user with this name."""
    db.execute('INSERT INTO user (id, name) VALUES (?, ?) ON CONFLICT (name) DO NOTHING', [str(uuid4()), name])
    return db.execute('SELECT id FROM user WHERE name = ?', [name]).fetchone()[0]


def create_task(user_id: str, transcript: list[dict[str, str]]) -> int:
    """Save a new running task and return its id."""
    text = json.dumps(transcript, ensure_ascii=False)
    sql = "INSERT INTO task (userId, transcript, status) VALUES (?, ?, 'running')"
    return db.execute(sql, [user_id, text]).lastrowid


def finish_task(task_id: int, transcript: list[dict[str, str]]) -> None:
    text = json.dumps(transcript, ensure_ascii=False)
    db.execute("UPDATE task SET transcript = ?, status = 'done' WHERE id = ?", [text, task_id])
