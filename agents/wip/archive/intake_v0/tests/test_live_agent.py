"""Live runs of the agent on the real model (costs money), against the seed data in the Postgres from
docker-compose.yml (database `intake_live_test`, dropped afterwards).

Run with `uv run --env-file <path to .env> pytest -m e2e agents/wip/archive/intake_v0`; skipped when ANTHROPIC_API_KEY is not set.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.agent import Deps, resolve

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'
LIVE_DB = 'intake_live_test'

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not os.environ.get('ANTHROPIC_API_KEY'), reason='ANTHROPIC_API_KEY is not set; '
                                                                       'live tests call the real model.'),
]


@pytest.fixture(scope='module')
def conn() -> Iterator[psycopg.Connection]:
    admin_url = db.url()
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS {LIVE_DB} WITH (FORCE)')
        admin.execute(f'CREATE DATABASE {LIVE_DB}')
    try:
        with db.connect(make_conninfo(admin_url, dbname=LIVE_DB)) as connection:
            db.init(connection)
            db.seed(connection)
            yield connection
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS {LIVE_DB} WITH (FORCE)')


@pytest.mark.parametrize(('source', 'name', 'tenant_id'), [
    ('phone', 'call_new_phone.json', 't_cedar'),  # unknown phone; the caller gives her name
    ('phone', 'call_spam.json', None),
])
def test_a_live_run_finds_the_right_tenant(conn: psycopg.Connection, source: str, name: str,
                                           tenant_id: str | None) -> None:
    match = resolve(Deps(conn), event_id=1, source=source, raw=(FIXTURES / source / name).read_text())
    print(f'\n{name}: {match}')
    assert match.tenant_id == tenant_id
