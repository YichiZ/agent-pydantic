"""The loader's world schema, built from the tiny world: tables, call turns, search, item accounts, read-only files."""
import json
import sqlite3

import pytest

from agents.wip.revenue import cli
from agents.wip.revenue.data import WORLD_TABLES, build_world, connect
from agents.wip.revenue.tests.tiny_world import (
    ACME,
    GLOBEX,
    GLOBEX_ORDER,
    LONG_CALL,
    LONG_CALL_TURNS,
    PLANTED_WORD,
    SHORT_CALL,
    SHORT_CALL_TURNS,
    TABLES,
)


@pytest.mark.parametrize('table', WORLD_TABLES)
def test_every_world_table_holds_the_tiny_rows(world, table):
    assert world.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] == len(TABLES[table])


def test_a_struct_column_round_trips_as_json(world):
    stored = world.execute("SELECT fields FROM roles WHERE id = 'role_sdr'").fetchone()['fields']
    expected = next(row['fields'] for row in TABLES['roles'] if row['id'] == 'role_sdr')
    assert json.loads(stored) == expected


def test_call_turns_has_one_row_per_turn(world):
    assert world.execute('SELECT COUNT(*) FROM call_turns').fetchone()[0] == LONG_CALL_TURNS + SHORT_CALL_TURNS == 312
    turn = world.execute('SELECT * FROM call_turns WHERE call_id = ? AND idx = 7', (LONG_CALL,)).fetchone()
    assert (turn['speaker_label'], turn['start_ms'], turn['internal']) == ('Dana Reyes', 70_000, 0)


def test_search_finds_a_word_planted_in_a_long_call_with_its_chunk(world):
    hits = world.execute('SELECT item_id, kind, part FROM search_index WHERE search_index MATCH ?',
                         (PLANTED_WORD,)).fetchall()
    assert [tuple(hit) for hit in hits] == [(LONG_CALL, 'call', '240-259')]


def test_search_indexes_every_item_kind(world):
    kinds = dict(world.execute('SELECT kind, COUNT(*) FROM search_index GROUP BY kind').fetchall())
    assert kinds == {'call': 15 + 1, 'email': 5, 'chat': 2, 'document': 2}


def test_item_accounts_joins_links_and_document_accounts(world):
    pairs = {tuple(row) for row in world.execute('SELECT item_id, account_id FROM item_accounts')}
    assert (GLOBEX_ORDER, GLOBEX) in pairs  # from the document's own account_id, no link
    assert (LONG_CALL, ACME) in pairs
    assert not any(item == SHORT_CALL for item, _ in pairs)
    assert all(account.startswith('acc_') for _, account in pairs)


def test_build_world_names_missing_tables():
    with pytest.raises(ValueError, match='calls'):
        build_world(sqlite3.connect(':memory:'), {name: rows for name, rows in TABLES.items() if name != 'calls'})


def test_connect_read_only_refuses_an_insert(tmp_path):
    path = tmp_path / 'world.sqlite'
    with connect(path, read_only=False) as conn:
        build_world(conn, TABLES)
    conn.close()
    reader = connect(path)
    assert reader.execute('SELECT name FROM accounts WHERE id = ?', (ACME,)).fetchone()['name'] == 'Acme Rockets'
    with pytest.raises(sqlite3.OperationalError, match='readonly'):
        reader.execute("INSERT INTO teams (id) VALUES ('team_new')")
    reader.close()


def test_connect_read_only_does_not_create_a_missing_file(tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        connect(tmp_path / 'missing.sqlite')
    assert not (tmp_path / 'missing.sqlite').exists()


def test_cli_unknown_command_exits_two(capsys):
    assert cli.main(['bogus']) == 2
    assert "unknown command 'bogus'" in capsys.readouterr().err
