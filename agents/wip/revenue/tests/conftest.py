"""Fixtures the offline tests share: the tiny world, built fresh in memory or as a file for each test."""
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from agents.wip.revenue import cli, data
from agents.wip.revenue.tests.tiny_world import TABLES


@pytest.fixture
def world() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    data.build_world(conn, TABLES)
    yield conn
    conn.close()


@pytest.fixture
def world_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The tiny world as the commands' world database, with no real .env read and no trace sent."""
    path = tmp_path / 'world.sqlite'
    conn = data.connect(path, read_only=False)
    data.build_world(conn, TABLES)
    conn.close()
    monkeypatch.setattr(data, 'WORLD_DB', path)
    monkeypatch.setattr(cli, 'load_dotenv', lambda: None)
    monkeypatch.setattr(cli, 'trace_to_logfire', lambda: None)
    return path
