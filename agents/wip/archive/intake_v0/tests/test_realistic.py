"""The realistic split offline: the seed is what make_seed writes and holds its traps, the cases load, and each case's
label in `labels.json` agrees with the seed and the raw event. No database, no model."""

import json
import re
from collections import Counter
from email.utils import getaddresses, parseaddr
from typing import Literal

import pytest
from pydantic import BaseModel, ConfigDict

from agents.wip.archive.intake_v0.evals import run
from agents.wip.archive.intake_v0.evals.realistic import make_seed
from agents.wip.archive.intake_v0.evals.run import EvalCase, load_cases

PATHS = run.split_paths('realistic')
SEED = json.loads(PATHS.seed.read_text())
CLIENTS = SEED['clients']
TENANT_PHONES = {tenant['id']: tenant['telephone'] for tenant in SEED['tenants']}
TENANT_NAMES = {tenant['id']: tenant['name'] for tenant in SEED['tenants']}
CASES = load_cases(PATHS.cases, PATHS.seed)
LABELS_PATH = PATHS.cases.parent / 'labels.json'
INBOXES = {'office@harbor-line.example': 't_harbor', 'office@cedar-ridge.example': 't_cedar',
           'office@summit-auto-home.example': 't_summit'}  # intake@clientdesk.example is shared by all tenants


class Label(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid')

    basis: Literal['contact', 'name', 'tenant_only', 'none']
    tenant_by: Literal['line', 'inbox', 'contact', 'name', 'business'] | None
    name: str | None
    candidates: list[str] = []
    note: str


LABELS = {case_id: Label.model_validate(label) for case_id, label in json.loads(LABELS_PATH.read_text()).items()}


# The seed.

def test_make_seed_reproduces_the_committed_seed() -> None:
    assert make_seed.render(make_seed.build()) == PATHS.seed.read_text()


def test_the_seed_holds_its_planted_traps() -> None:
    assert len(SEED['tenants']) == 3 and 550 <= len(CLIENTS) <= 650
    assert len({c['id'] for c in CLIENTS}) == len(CLIENTS)
    assert {c['tenant_id'] for c in CLIENTS} <= set(TENANT_PHONES)
    tenants_by_name = Counter(name for name, _ in {(c['name'], c['tenant_id']) for c in CLIENTS})
    assert any(n >= 2 for n in tenants_by_name.values()), 'no full name at two tenants'
    in_tenant = Counter((c['name'], c['tenant_id']) for c in CLIENTS)
    assert any(n >= 2 for n in in_tenant.values()), 'no name twice in a tenant'
    assert any(n >= 2 for n in Counter(c['email'] for c in CLIENTS if c['email']).values()), 'no shared email'
    assert any(c['email'] is None for c in CLIENTS) and any(c['telephone'] is None for c in CLIENTS)
    assert not {c['telephone'] for c in CLIENTS} & set(TENANT_PHONES.values())


def test_only_planted_names_repeat() -> None:
    planted = ({name for name, *_ in make_seed.CROSS_TENANT_NAMES + make_seed.SAME_PERSON_TWO_TENANTS}
               | {name for _, name in make_seed.TWIN_NAMES})
    assert {name for name, n in Counter(c['name'] for c in CLIENTS).items() if n > 1} == planted


# The cases and their labels.

def test_the_realistic_cases_load() -> None:
    assert load_cases(PATHS.cases, PATHS.seed) == CASES


def test_every_case_has_exactly_one_label() -> None:
    assert set(LABELS) == {case.id for case in CASES}


def digits(text: str | None) -> str:
    return re.sub(r'\D', '', text or '')


def sender(source: str, event: dict) -> str:
    return event['data']['from'] if source == 'phone' else parseaddr(event['from'])[1]


def contact_matches(source: str, who: str) -> list[dict]:
    """As db.find_clients: phone digits equal, or email equal in any case."""
    if source == 'phone':
        return [c for c in CLIENTS if digits(who) and digits(c['telephone']) == digits(who)]
    return [c for c in CLIENTS if c['email'] and c['email'].lower() == who.lower()]


def name_matches(name: str) -> list[dict]:
    """As db.find_clients_by_name, on the client's own name only."""
    return [c for c in CLIENTS if name.lower() in c['name'].lower()]


def tenant_told(case: EvalCase, label: Label, event: dict, who: str) -> str | None:
    """Why label.tenant_by does not tell case.tenant_id, or None if it does."""
    if label.tenant_by == 'line':  # the agent has no lookup by line, so the greeting must name the tenant
        line = event['data']['to'] if case.source == 'phone' else ''
        if digits(line) != digits(TENANT_PHONES[case.tenant_id]):
            return f'the call went to {line!r}'
        word = TENANT_NAMES[case.tenant_id].split()[0].lower()
        return None if word in event['data']['transcript'].lower() else f'the transcript never says {word!r}'
    if label.tenant_by == 'business':
        name = TENANT_NAMES[case.tenant_id]
        return None if name.lower() in json.dumps(event).lower() else f'the event never names {name!r}'
    if label.tenant_by == 'inbox':
        to = [address.lower() for _, address in getaddresses([event.get('to', '')])]
        return None if any(INBOXES.get(a) == case.tenant_id for a in to) else f'no inbox of the tenant in {to}'
    found = contact_matches(case.source, who) if label.tenant_by == 'contact' else name_matches(label.name or '')
    tenants = {c['tenant_id'] for c in found}
    return None if tenants == {case.tenant_id} else f'{label.tenant_by} matches tenants {sorted(tenants)}'


def problems(case: EvalCase, label: Label, event: dict, text: str) -> list[str]:
    who = sender(case.source, event)
    by_contact = {c['id'] for c in contact_matches(case.source, who)}
    in_text = label.name is None or label.name.lower() in text.lower()
    found = []
    if (case.tenant_id is None) != (label.basis == 'none'):
        found.append(f'tenant {case.tenant_id} with basis {label.basis}')
    if case.tenant_id is None:
        if label.tenant_by is not None:
            found.append(f'no tenant but tenant_by {label.tenant_by}')
        return found
    if label.tenant_by is None:
        found.append('a tenant but no tenant_by')
    elif reason := tenant_told(case, label, event, who):
        found.append(f'tenant_by {label.tenant_by}: {reason}')
    own = {c['id'] for c in name_matches(label.name or '') if label.name and c['tenant_id'] == case.tenant_id}
    if label.basis == 'contact' and by_contact != {case.client_id}:
        found.append(f'sender {who} matches {sorted(by_contact)}, not just {case.client_id}')
    if label.basis == 'name':
        if not label.name or not in_text:
            found.append(f'name {label.name!r} is not in the event')
        elif own != {case.client_id}:
            found.append(f'{label.name!r} at {case.tenant_id} matches {sorted(own)}, not just {case.client_id}')
    if label.basis in ('contact', 'name') and case.client_id is None:
        found.append(f'basis {label.basis} but no client')
    if label.basis == 'tenant_only':
        tenant_of = {c['id']: c['tenant_id'] for c in CLIENTS}
        candidates = set(label.candidates)
        if case.client_id is not None:
            found.append(f'basis tenant_only but client {case.client_id}')
        if len(candidates) == 1:
            found.append(f'one candidate {label.candidates}: that is a client, not tenant_only')
        if others := sorted(c for c in candidates if tenant_of.get(c) != case.tenant_id):
            found.append(f'candidates not at {case.tenant_id}: {others}')
        if label.name and not in_text:
            found.append(f'name {label.name!r} is not in the event')
        elif label.name and candidates != own:
            found.append(f'{label.name!r} at {case.tenant_id} matches {sorted(own)}, '
                         f'candidates are {sorted(candidates)}')
        if missing := sorted({c for c in by_contact if tenant_of[c] == case.tenant_id} - candidates):
            found.append(f'sender {who} matches {missing} at the tenant, not in candidates')
    return found


@pytest.mark.parametrize('case', CASES, ids=lambda c: c.id)
def test_each_label_agrees_with_the_seed_and_the_event(case: EvalCase) -> None:
    assert case.id in LABELS, f'{case.id}: no label'
    text = (run.FIXTURES / case.path).read_text()
    found = problems(case, LABELS[case.id], json.loads(text), text)
    assert not found, f'{case.id}: ' + '; '.join(found)


def test_the_label_checks_catch_a_wrong_label() -> None:
    client = next(c for c in CLIENTS if c['telephone'] and len(contact_matches('phone', c['telephone'])) == 1)
    case = EvalCase(id='x', source='phone', path='unused', tenant_id=client['tenant_id'], client_id=client['id'],
                    category='known_contact')
    event = {'data': {'from': client['telephone'], 'to': TENANT_PHONES[client['tenant_id']], 'transcript': f'Thank you for calling {TENANT_NAMES[client["tenant_id"]]}.'}}
    text = json.dumps(event)
    good = Label(basis='contact', tenant_by='line', name=None, note='')
    assert problems(case, good, event, text) == []
    wrong = good.model_copy(update={'basis': 'name', 'name': 'Nobody Here'})
    assert problems(case, wrong, event, text) == ["name 'Nobody Here' is not in the event"]
