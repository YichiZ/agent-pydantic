"""Fixtures the offline tests share: the database in db/, read fresh."""
import pytest

from agents.wip.archive.collections.data_model import CollectionsDb
from agents.wip.archive.collections.environment import fresh_store
from agents.wip.archive.collections.evals.tasks import DB_PATH, DOCUMENTS_DIR
from agents.wip.archive.collections.store import Store


@pytest.fixture(scope='module')
def db() -> CollectionsDb:
    return CollectionsDb.load(DB_PATH)


@pytest.fixture
def store() -> Store:
    return fresh_store(DB_PATH, DOCUMENTS_DIR)
