"""Offline tests: signature, raw keys, and the agent on a scripted model. No Redis, Postgres or LLM."""

import hashlib
import hmac
import json
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, RetryPromptPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agents.wip.archive.intake_v0 import agent as agent_module
from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.agent import Deps, TenantMatch, agent, resolve
from agents.wip.archive.intake_v0.ingest import signature_ok
from agents.wip.archive.intake_v0.tests.scripted import scripted_model

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'
SEED = json.loads((FIXTURES / 'seed.json').read_text())


# Webhook signature.

def sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_a_correct_signature_passes() -> None:
    assert signature_ok(b'{"id": "x"}', sign(b'{"id": "x"}', 's3cret'), 's3cret')


@pytest.mark.parametrize('header', [None, '', 'deadbeef', sign(b'{"id": "y"}', 's3cret'), sign(b'{"id": "x"}', 'other')])
def test_a_missing_or_wrong_signature_fails(header: str | None) -> None:
    assert not signature_ok(b'{"id": "x"}', header, 's3cret')


def test_no_secret_configured_rejects_everything() -> None:
    assert not signature_ok(b'{}', sign(b'{}', ''), '')


# Raw storage key.

def test_raw_key_is_source_then_source_id() -> None:
    assert db.raw_key('phone', 'call_7f3a01') == 'phone/call_7f3a01.json'


@pytest.mark.parametrize('source_id', ['', '../etc/passwd', 'a/b', '.hidden', 'x' * 200, 'name with space'])
def test_raw_key_rejects_ids_that_could_escape_the_folder(source_id: str) -> None:
    with pytest.raises(ValueError):
        db.raw_key('phone', source_id)


def test_raw_key_rejects_an_unknown_source() -> None:
    with pytest.raises(ValueError):
        db.raw_key('fax', 'abc')


# The agent, with the database lookups replaced by the seed data.

def seed_rows() -> list[dict[str, str]]:
    tenants = {tenant['id']: tenant['name'] for tenant in SEED['tenants']}
    return [{'client_id': client['id'], 'tenant_id': client['tenant_id'], 'name': client['name'],
             'telephone': client['telephone'], 'email': client['email'], 'tenant_name': tenants[client['tenant_id']]}
            for client in SEED['clients']]


@pytest.fixture
def fake_db(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = seed_rows()
    digits = lambda value: ''.join(ch for ch in value or '' if ch.isdigit())  # noqa: E731

    def find_clients(conn: object, phone: str | None, email: str | None) -> list[dict[str, str]]:
        return [row for row in rows if (phone and digits(row['telephone']) == digits(phone))
                or (email and row['email'].lower() == email.lower())]

    def find_by_name(conn: object, name: str) -> list[dict[str, str]]:
        return [row for row in rows if name.lower() in row['name'].lower() or name.lower() in row['tenant_name'].lower()]

    monkeypatch.setattr(db, 'find_clients', find_clients)
    monkeypatch.setattr(db, 'find_clients_by_name', find_by_name)
    monkeypatch.setattr(db, 'tenant_exists', lambda conn, tenant_id: tenant_id in {t['id'] for t in SEED['tenants']})
    monkeypatch.setattr(db, 'client_tenant',
                        lambda conn, client_id: next((r['tenant_id'] for r in rows if r['client_id'] == client_id), None))


def run_fixture(name: str, source: str) -> TenantMatch:
    raw = (FIXTURES / source / name).read_text()
    with agent.override(model=FunctionModel(scripted_model)):
        return resolve(Deps(conn=None), event_id=1, source=source, raw=raw)


@pytest.mark.usefixtures('fake_db')
@pytest.mark.parametrize(('source', 'name', 'tenant_id', 'client_id'), [
    ('phone', 'call_known_phone.json', 't_harbor', 'c_1001'),
    ('phone', 'call_new_phone.json', 't_cedar', 'c_2001'),
    ('phone', 'call_spam.json', None, None),
    ('gmail', 'msg_known_email.json', 't_summit', 'c_3001'),
    ('gmail', 'msg_new_email.json', 't_cedar', 'c_2002'),
])
def test_the_scripted_agent_resolves_each_fixture(source: str, name: str, tenant_id: str | None,
                                                  client_id: str | None) -> None:
    match = run_fixture(name, source)
    assert (match.tenant_id, match.client_id) == (tenant_id, client_id)
    assert match.evidence


def answers(*outputs: dict[str, object]):
    """A model that gives each output in turn, recording the retry prompts it receives."""
    retries: list[str] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        retries[:] = [str(part.content) for message in messages for part in message.parts
                      if isinstance(part, RetryPromptPart) or getattr(part, 'outcome', None) == 'retried']
        output = outputs[min(len(retries), len(outputs) - 1)]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, output)])

    return model, retries


@pytest.mark.usefixtures('fake_db')
@pytest.mark.parametrize(('bad', 'reason'), [
    ({'tenant_id': 't_nowhere', 'client_id': None, 'evidence': 'guess'}, 'does not exist'),
    ({'tenant_id': 't_harbor', 'client_id': 'c_2001', 'evidence': 'mixed'}, 'does not belong'),
    ({'tenant_id': None, 'client_id': 'c_2001', 'evidence': 'half'}, 'without a tenant_id'),
])
def test_the_output_validator_sends_a_wrong_answer_back(bad: dict[str, object], reason: str) -> None:
    good = {'tenant_id': 't_cedar', 'client_id': 'c_2001', 'evidence': 'Caller named Priya Ramanathan.'}
    model, retries = answers(bad, good)
    with agent.override(model=FunctionModel(model)):
        match = resolve(Deps(conn=None), event_id=1, source='phone', raw='{"id": "x"}')
    assert match.tenant_id == 't_cedar'
    assert len(retries) == 1 and reason in retries[0]


def test_the_prompt_marks_the_event_as_data() -> None:
    prompt = agent_module.prompt(42, 'phone', '{"id": "x"}')
    assert '<event>\n{"id": "x"}\n</event>' in prompt and 'data' in prompt
