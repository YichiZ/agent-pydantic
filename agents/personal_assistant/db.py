"""SQLite storage for users, their tasks and their calendars, in `assistant.db` next to this file."""

import json
import sqlite3
from datetime import datetime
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
    CREATE TABLE IF NOT EXISTS calendar (
        id INTEGER PRIMARY KEY,
        userId TEXT NOT NULL REFERENCES user (id),
        title TEXT NOT NULL,
        startsAt TEXT NOT NULL,  -- local time, YYYY-MM-DD HH:MM
        endsAt TEXT NOT NULL
    );
""")


def get_or_create_user(name: str) -> str:
    """The id of the user with this name."""
    db.execute('INSERT INTO user (id, name) VALUES (?, ?) ON CONFLICT (name) DO NOTHING', [str(uuid4()), name])
    return db.execute('SELECT id FROM user WHERE name = ?', [name]).fetchone()[0]


def load_transcript(task_id: UUID) -> list[dict]:
    """The task's messages so far; empty for a new task."""
    row = db.execute('SELECT transcript FROM task WHERE id = ?', [str(task_id)]).fetchone()
    return json.loads(row[0]) if row else []


def save_task(task_id: UUID, user_id: str, transcript: list[dict], status: str) -> None:
    """Create the task, or update it if it exists."""
    db.execute(
        """INSERT INTO task (id, userId, transcript, status) VALUES (?, ?, ?, ?)
           ON CONFLICT (id) DO UPDATE SET transcript = excluded.transcript, status = excluded.status""",
        [str(task_id), user_id, json.dumps(transcript, ensure_ascii=False), status],
    )


def get_calendar_events(user_id: str, start: str, end: str) -> list[dict[str, str]]:
    """The user's events that overlap the time between start and end, in order."""
    start, end = (f'{datetime.fromisoformat(time):%Y-%m-%d %H:%M}' for time in (start, end))
    rows = db.execute(
        'SELECT title, startsAt, endsAt FROM calendar WHERE userId = ? AND startsAt < ? AND endsAt > ? ORDER BY startsAt',
        [user_id, end, start],
    )
    return [{'title': title, 'start': starts_at, 'end': ends_at} for title, starts_at, ends_at in rows]
