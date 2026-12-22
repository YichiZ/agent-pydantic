import os

import logfire
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from agents.intake import jobs

DATABASE_URL_TEST = os.environ.get('DATABASE_URL_TEST',
                                   'postgresql://postgres:postgres@localhost:5434/book_study_test')
LOCAL = {'localhost', '127.0.0.1', '::1'}


@pytest.fixture(autouse=True, scope='session')
def logfire_off():
    """run_event opens a Logfire span; configure Logfire once, sending and printing nothing, so it doesn't warn."""
    logfire.configure(send_to_logfire=False, console=False)


@pytest.fixture(autouse=True)
def no_live_database(monkeypatch):
    """Other modules call load_dotenv() at import, which can put the live shared DATABASE_URL in the environment."""
    monkeypatch.delenv('DATABASE_URL', raising=False)


@pytest.fixture
def database(monkeypatch):
    """DATABASE_URL set to a local Postgres with an empty healthcare_intake schema; nothing else in it is touched."""
    info = conninfo_to_dict(DATABASE_URL_TEST)
    if not {info.get('host'), info.get('hostaddr', 'localhost')} <= LOCAL:
        pytest.fail('DATABASE_URL_TEST must be on localhost: these tests drop the healthcare_intake schema')
    monkeypatch.setenv('DATABASE_URL', DATABASE_URL_TEST)
    try:
        conn = jobs.connect()
    except jobs.Unavailable as e:
        pytest.skip(f'needs a local Postgres: {e}')
    drop = 'DROP SCHEMA IF EXISTS healthcare_intake CASCADE'
    with psycopg.connect(DATABASE_URL_TEST, autocommit=True) as cleaner:  # tests may kill `conn`
        cleaner.execute(drop)
        jobs.init_db(conn)
        yield conn
        conn.close()
        cleaner.execute(drop)
