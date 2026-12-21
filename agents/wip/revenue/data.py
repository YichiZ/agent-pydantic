"""SalesWorlds in SQLite: the world the agent reads, and the benchmark tables that only the eval opens.

`load()` reads the Parquet files once (`uv run --with pyarrow python -m agents wip.revenue load-data`) and writes two
files. `build_world` turns the world tables into the schema the queries read: one SQLite table per input table, with
list and struct columns as JSON text, plus `call_turns`, `item_accounts` and the full-text `search_index`.
"""
import itertools
import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

NOW = '2026-09-27T23:59:59-07:00'
WORLD_TABLES = ('users', 'teams', 'roles', 'accounts', 'contacts', 'opportunities', 'contact_roles', 'account_team',
                'activities', 'tasks', 'field_history', 'calendar', 'calls', 'emails', 'chat', 'documents', 'links')
BENCHMARK_TABLES = ('questions', 'answer_keys', 'gold_evidence', 'absences')
BENCHMARK_DIR = Path(__file__).parent / 'evals' / '.benchmark'
WORLD_DB = BENCHMARK_DIR / 'world.sqlite'
BENCHMARK_DB = BENCHMARK_DIR / 'benchmark.sqlite'
SOURCE_DIR = BENCHMARK_DIR / 'salesworlds' / 'data'
PARQUET_FILE = 'test-00000-of-00001.parquet'
LOAD_COMMAND = 'uv run --with pyarrow python -m agents wip.revenue load-data'
CHUNK_TURNS = 20  # call turns per search_index row
BATCH_ROWS = 10_000

Rows = Sequence[Mapping[str, Any]]


def build_world(conn: sqlite3.Connection, tables: Mapping[str, Rows]) -> None:
    """Write the world tables and the derived ones into `conn`, in one transaction."""
    missing = [name for name in WORLD_TABLES if not tables.get(name)]
    if missing:
        raise ValueError(f'world tables missing or empty: {", ".join(missing)}')
    with conn:
        for name in WORLD_TABLES:
            _write_table(conn, name, tables[name])
        _write_call_turns(conn, tables['calls'])
        conn.execute("""CREATE TABLE item_accounts AS
                        SELECT item_id, subject_id AS account_id FROM links WHERE subject_id GLOB 'acc_*'
                        UNION SELECT id, account_id FROM documents WHERE account_id IS NOT NULL""")
        _write_search_index(conn, tables)
        _create_indexes(conn, (*WORLD_TABLES, 'item_accounts'))


def load(source_dir: Path = SOURCE_DIR, world_db: Path = WORLD_DB, benchmark_db: Path = BENCHMARK_DB) -> dict[str, int]:
    """Read every SalesWorlds table from Parquet and write `world_db` and `benchmark_db`. Returns rows per table."""
    try:
        import pyarrow.parquet as parquet
    except ModuleNotFoundError as error:
        raise ModuleNotFoundError(f'loading needs pyarrow, not a project dependency: {LOAD_COMMAND}') from error
    missing = [name for name in (*WORLD_TABLES, *BENCHMARK_TABLES) if not (source_dir / name / PARQUET_FILE).is_file()]
    if missing:
        raise FileNotFoundError(f'no {PARQUET_FILE} under {source_dir} for: {", ".join(missing)}')

    def read(names: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        return {name: parquet.read_table(source_dir / name / PARQUET_FILE).to_pylist() for name in names}

    return {**_write_file(world_db, read(WORLD_TABLES), build_world),
            **_write_file(benchmark_db, read(BENCHMARK_TABLES), _write_benchmark)}


def connect(path: Path, read_only: bool = True) -> sqlite3.Connection:
    """A connection whose rows read by column name. Read-only never creates the file and refuses every write."""
    conn = sqlite3.connect(f'{path.resolve().as_uri()}?mode=ro', uri=True) if read_only else sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _write_file(path: Path, tables: Mapping[str, Rows],
                write: Callable[[sqlite3.Connection, Mapping[str, Rows]], None]) -> dict[str, int]:
    """Build a fresh file beside `path`, then swap it in, so a failed load never leaves a half-written `path`."""
    temp = path.with_name(f'{path.name}.tmp')
    temp.unlink(missing_ok=True)
    conn = connect(temp, read_only=False)
    try:
        write(conn, tables)
    finally:
        conn.close()
    temp.replace(path)
    return {name: len(rows) for name, rows in tables.items()}


def _write_benchmark(conn: sqlite3.Connection, tables: Mapping[str, Rows]) -> None:
    with conn:
        for name in BENCHMARK_TABLES:
            _write_table(conn, name, tables[name])
        _create_indexes(conn, BENCHMARK_TABLES)


def _write_table(conn: sqlite3.Connection, name: str, rows: Rows) -> None:
    """One table with the rows' columns, `id` as primary key when present; lists and structs become JSON text."""
    columns = list(dict.fromkeys(key for row in rows for key in row))
    definitions = ', '.join(f'{_quote(column)} PRIMARY KEY' if column == 'id' else _quote(column) for column in columns)
    conn.execute(f'CREATE TABLE {_quote(name)} ({definitions})')
    insert = f'INSERT INTO {_quote(name)} VALUES ({", ".join("?" * len(columns))})'
    for batch in itertools.batched(rows, BATCH_ROWS):
        conn.executemany(insert, [[_cell(row.get(column)) for column in columns] for row in batch])


def _write_call_turns(conn: sqlite3.Connection, calls: Rows) -> None:
    conn.execute('CREATE TABLE call_turns (call_id, idx, speaker_id, speaker_label, internal, start_ms, end_ms, text, '
                 'PRIMARY KEY (call_id, idx))')
    conn.executemany('INSERT INTO call_turns VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                     ((call['id'], turn['index'], turn['speaker_id'], turn['speaker_label'], turn['internal'],
                       turn['start_ms'], turn['end_ms'], turn['text'])
                      for call in calls for turn in call['turns'] or ()))


def _write_search_index(conn: sqlite3.Connection, tables: Mapping[str, Rows]) -> None:
    conn.execute('CREATE VIRTUAL TABLE search_index USING fts5('
                 'item_id UNINDEXED, kind UNINDEXED, part UNINDEXED, at UNINDEXED, text)')
    conn.executemany('INSERT INTO search_index VALUES (?, ?, ?, ?, ?)', _search_rows(tables))


def _search_rows(tables: Mapping[str, Rows]) -> Iterator[tuple[str, str, str | None, str, str]]:
    """(item_id, kind, part, at, text): one row per email, chat message and document, one per 20 turns of a call."""
    for email in tables['emails']:
        yield email['id'], 'email', None, email['sent_at'], _join(email['subject'], email['text'])
    for message in tables['chat']:
        yield message['id'], 'chat', None, message['sent_at'], _join(message['text'])
    for document in tables['documents']:
        yield document['id'], 'document', None, document['filed_at'], _join(document['title'], document['text'])
    for call in tables['calls']:
        for chunk in itertools.batched(call['turns'] or (), CHUNK_TURNS):
            text = '\n'.join(f'{turn["speaker_label"]}: {turn["text"]}' for turn in chunk)
            yield call['id'], 'call', f'{chunk[0]["index"]}-{chunk[-1]["index"]}', call['recorded_at'], text


def _create_indexes(conn: sqlite3.Connection, tables: Sequence[str]) -> None:
    """An index on every `*_id` column, which covers every join and `links(item_id)`, `links(subject_id)`."""
    for table in tables:
        for column in (row[1] for row in conn.execute(f'PRAGMA table_info({_quote(table)})').fetchall()):
            if column.endswith('_id'):
                conn.execute(f'CREATE INDEX {_quote(f"ix_{table}_{column}")} ON {_quote(table)} ({_quote(column)})')


def _cell(value: Any) -> Any:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value


def _join(*parts: str | None) -> str:
    return '\n'.join(part for part in parts if part)


def _quote(identifier: str) -> str:
    """A safe SQL identifier: the input's column names include keywords such as `end` and `primary`."""
    return '"' + identifier.replace('"', '""') + '"'
