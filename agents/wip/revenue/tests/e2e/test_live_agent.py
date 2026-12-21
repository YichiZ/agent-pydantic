"""One live run of the agent: the real default model over the real world database, checked on structure only.

Run with `uv run pytest -m e2e agents/wip/revenue -q -s`. Skipped without the world database (see the README) or the
Codex login the default model uses. It spends real subscription use, so it is one question.
"""
import asyncio
import os
import sqlite3
from pathlib import Path

import pytest

from agents.wip.revenue import data
from agents.wip.revenue.agent import MAX_REQUESTS, MODEL, run_ask
from agents.wip.revenue.outputs import Answer
from agents.wip.revenue.queries import Ctx

CODEX_LOGIN = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')) / 'auth.json'
ASKER = 'nikhil.rao@holdright.example'
QUESTION = 'What is the current state of our relationship with Yardleigh Care, and who are our contacts there?'

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not data.WORLD_DB.is_file(),
                       reason=f'no world database at {data.WORLD_DB}; build it with: {data.LOAD_COMMAND}'),
    pytest.mark.skipif(not CODEX_LOGIN.is_file(),
                       reason=f'no Codex login at {CODEX_LOGIN}; {MODEL} runs on it (log in with the Codex CLI).'),
]


def record_ids(conn: sqlite3.Connection) -> frozenset[str]:
    """Every id in every world table that has an `id` column."""
    with_id = [name for name in data.WORLD_TABLES
               if any(column['name'] == 'id' for column in conn.execute(f'PRAGMA table_info("{name}")'))]
    return frozenset(row[0] for name in with_id for row in conn.execute(f'SELECT id FROM "{name}"'))


def test_a_live_answer_about_one_account_cites_only_records_in_the_world() -> None:
    conn = data.connect(data.WORLD_DB)
    try:
        (user_id,) = conn.execute('SELECT id FROM users WHERE email = ?', (ASKER,)).fetchone()
        result = asyncio.run(run_ask(QUESTION, Ctx(conn, user_id)))
        known = record_ids(conn)
    finally:
        conn.close()
    cited = {source for claim in result.answer.claims for source in claim.source_ids}
    print(f'\n{MODEL}: {result.requests} requests, {result.seconds:.1f}s, ${result.cost_usd:.4f} at API prices, '
          f'{len(result.answer.claims)} claims citing {len(cited)} records')
    assert isinstance(result.answer, Answer)
    assert result.answer.claims, f'no claims; the agent said: {result.answer.text}'
    assert cited <= known, f'cited ids not in the world: {sorted(cited - known)}'
    assert 1 <= result.requests <= MAX_REQUESTS
