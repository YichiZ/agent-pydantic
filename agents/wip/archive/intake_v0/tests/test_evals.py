"""The intake eval: scoring, aggregation and the case file offline; the whole runner on Postgres with the scripted
model (`-m services`). No test here calls a real model."""

import json
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.agent import agent
from agents.wip.archive.intake_v0.evals import run
from agents.wip.archive.intake_v0.evals.run import (
    CaseFileError,
    EvalCase,
    Trial,
    compare,
    load_cases,
    outcome,
    summarize,
)
from agents.wip.archive.intake_v0.tests.scripted import scripted_model

SEED = json.loads(db.SEED_PATH.read_text())
CASES = load_cases()
# The scripted model only reads phone numbers, emails and full names, so its tests use these easy fixtures.
EASY = [
    {'id': 'call_known_phone', 'source': 'phone', 'path': 'phone/call_known_phone.json', 'tenant_id': 't_harbor', 'client_id': 'c_1001', 'category': 'known_contact'},
    {'id': 'call_new_phone', 'source': 'phone', 'path': 'phone/call_new_phone.json', 'tenant_id': 't_cedar', 'client_id': 'c_2001', 'category': 'changed_contact'},
    {'id': 'call_spam', 'source': 'phone', 'path': 'phone/call_spam.json', 'tenant_id': None, 'client_id': None, 'category': 'no_tenant'},
    {'id': 'call_b02', 'source': 'phone', 'path': 'batch/phone/call_b02.json', 'tenant_id': 't_summit', 'client_id': 'c_3002', 'category': 'look_alike'},
    {'id': 'msg_b03', 'source': 'gmail', 'path': 'batch/gmail/msg_b03.json', 'tenant_id': None, 'client_id': None, 'category': 'no_tenant'},
]


@pytest.fixture
def easy_cases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps(EASY))
    monkeypatch.setattr(run, 'CASES_PATH', path)
    monkeypatch.setattr(run, 'BASELINE_PATH', tmp_path / 'baseline.json')


def case(tenant_id: str | None, client_id: str | None, category: str = 'known_contact', id: str = 'c1') -> EvalCase:
    return EvalCase(id=id, source='phone', path='phone/call_known_phone.json', tenant_id=tenant_id,
                    client_id=client_id, category=category)


# Scoring one answer.

@pytest.mark.parametrize(('expected', 'got', 'result'), [
    (('t_harbor', 'c_1001'), ('t_harbor', 'c_1001'), 'right'),
    ((None, None), (None, None), 'right'),
    (('t_harbor', 'c_1001'), ('t_harbor', 'c_1002'), 'wrong client'),
    (('t_harbor', 'c_1001'), ('t_harbor', None), 'no client'),  # right tenant, client left empty
    (('t_harbor', None), ('t_harbor', None), 'right'),  # only the tenant can be told
    (('t_harbor', None), ('t_harbor', 'c_1001'), 'wrong client'),  # a guess where none was possible
    (('t_harbor', 'c_1001'), (None, None), 'unmatched'),
    (('t_harbor', 'c_1001'), ('t_summit', 'c_3002'), 'wrong tenant'),
    ((None, None), ('t_summit', 'c_3001'), 'wrong tenant'),  # spam given a tenant
    ((None, None), ('t_summit', None), 'wrong tenant'),
])
def test_each_answer_lands_in_one_outcome(expected, got, result) -> None:
    assert outcome(case(*expected), *got) == result


# Aggregating trials.

def trial(case_id: str, category: str, result: str, seconds: float = 1.0, cost: float | None = 0.01) -> Trial:
    return Trial(case_id=case_id, category=category, outcome=result, seconds=seconds, cost_usd=cost)


def test_the_summary_counts_outcomes_pass_k_and_categories() -> None:
    trials = [trial('a', 'known_contact', 'right', 1.0), trial('a', 'known_contact', 'right', 3.0),
              trial('b', 'no_tenant', 'right', 2.0), trial('b', 'no_tenant', 'wrong tenant', 2.0)]
    summary = summarize(trials, model='m')
    assert (summary.model, summary.k, summary.cases, summary.trials) == ('m', 2, 2, 4)
    assert (summary.accuracy, summary.pass_k) == (0.75, 0.5)
    assert summary.outcomes == {'right': 3, 'wrong client': 0, 'no client': 0, 'unmatched': 0, 'wrong tenant': 1,
                               'error': 0}
    assert summary.by_category == {'known_contact': 1.0, 'no_tenant': 0.5}
    assert (summary.seconds, summary.cost_usd) == (2.0, 0.01)


def test_one_unpriced_trial_makes_the_cost_not_measured() -> None:
    summary = summarize([trial('a', 'known_contact', 'right'), trial('b', 'look_alike', 'right', cost=None)], 'm')
    assert summary.cost_usd is None
    assert 'cost not measured' in '\n'.join(run.summary_lines(summary))


def test_a_crashed_trial_counts_against_accuracy_but_not_its_cost() -> None:
    summary = summarize([trial('a', 'known_contact', 'right'), trial('b', 'look_alike', 'error', cost=None)], 'm')
    assert (summary.accuracy, summary.outcomes['error'], summary.cost_usd) == (0.5, 1, 0.01)


def test_the_change_from_the_baseline_flags_what_got_worse() -> None:
    before = summarize([trial('a', 'known_contact', 'right', 2.0, 0.02)], 'm')
    now = summarize([trial('a', 'known_contact', 'unmatched', 1.0, 0.03)], 'm')
    lines = {line.split()[0]: line for line in compare(now, before)}
    assert 'WORSE' in lines['accuracy'] and 'WORSE' in lines['unmatched'] and 'WORSE' in lines['cost_usd']
    assert 'WORSE' not in lines['seconds'] and '-1.0000' in lines['seconds']


def test_outcomes_are_compared_as_shares_of_trials_not_counts() -> None:
    before = summarize([trial('a', 'known_contact', 'right')] * 3, 'm')  # k=3
    now = summarize([trial('a', 'known_contact', 'right')], 'm')  # k=1, same accuracy
    lines = {line.split()[0]: line for line in compare(now, before)}
    assert 'WORSE' not in lines['right'] and '+0.0000' in lines['right']


# The case file.

def test_the_case_file_has_unique_ids_and_known_categories() -> None:
    assert len(CASES) == 27 and len({c.id for c in CASES}) == 27
    assert {c.category for c in CASES} <= set(run.CATEGORIES)


@pytest.mark.parametrize('c', CASES, ids=lambda c: c.id)
def test_each_case_points_at_a_fixture_and_seeded_ids(c: EvalCase) -> None:
    assert (run.FIXTURES / c.path).is_file() and c.source == Path(c.path).parent.name
    clients = {client['id']: client['tenant_id'] for client in SEED['clients']}
    if c.client_id is None:  # no tenant, or only the tenant can be told
        assert c.tenant_id is None or c.tenant_id in {tenant['id'] for tenant in SEED['tenants']}
    else:
        assert clients[c.client_id] == c.tenant_id
    assert (c.tenant_id is None) == (c.category in ('no_tenant', 'injection', 'ambiguous'))


@pytest.mark.parametrize(('change', 'message'), [
    ({'path': 'phone/missing.json'}, 'no fixture'),
    ({'tenant_id': 't_nowhere'}, 'not in the seed'),
    ({'client_id': 'c_3001'}, 'not in the seed'),  # a real client, at another tenant
    ({'tenant_id': None}, 'not in the seed'),
    ({'category': 'other'}, 'category'),
])
def test_a_bad_case_file_fails_before_any_model_call(tmp_path: Path, change: dict, message: str) -> None:
    good = {'id': 'x', 'source': 'phone', 'path': 'phone/call_known_phone.json', 'tenant_id': 't_harbor',
            'client_id': 'c_1001', 'category': 'known_contact'}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([{**good, **change}]))
    with pytest.raises(CaseFileError, match=message):
        load_cases(path)


def test_a_bad_case_file_exits_2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / 'cases.json'
    path.write_text('[{"id": "x"}]')
    monkeypatch.setattr(run, 'CASES_PATH', path)
    assert run.main([]) == 2


# The whole runner, on the compose Postgres, with the scripted model.

@pytest.mark.services
def test_the_runner_scores_every_case_with_the_scripted_model(easy_cases: None, monkeypatch: pytest.MonkeyPatch,
                                                              tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(agent, 'model', FunctionModel(scripted_model))  # not override: trials run on other threads

    assert run.main(['--trials', '2']) == 0
    out = capsys.readouterr().out
    assert '5 cases, 10 trials' in out and 'accuracy 1.0000' in out and 'pass^2 1.0000' in out
    assert 'cost not measured' in out and 'No baseline yet' in out

    assert run.main(['--trials', '2', '--save']) == 0
    saved = run.Summary.model_validate_json((tmp_path / 'baseline.json').read_text())
    assert (saved.k, saved.trials, saved.outcomes['right'], saved.cost_usd) == (2, 10, 10, None)
    assert saved.seconds > 0

    assert run.main(['--case', 'call_b02', 'msg_b03']) == 0
    out = capsys.readouterr().out
    assert '2 cases, 2 trials' in out and 'Against the baseline' in out


@pytest.mark.services
def test_a_wrong_tenant_exits_1(easy_cases: None, monkeypatch: pytest.MonkeyPatch) -> None:
    def always_harbor(messages, info):
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
                                                 {'tenant_id': 't_harbor', 'client_id': None, 'evidence': 'x'})])

    monkeypatch.setattr(agent, 'model', FunctionModel(always_harbor))
    assert run.main(['--case', 'call_spam']) == 1


@pytest.mark.services
def test_an_agent_that_raises_is_a_scored_error(easy_cases: None, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    def broken(messages, info):
        raise RuntimeError('model unavailable')

    monkeypatch.setattr(agent, 'model', FunctionModel(broken))
    assert run.main(['--case', 'call_known_phone']) == 0
    out = capsys.readouterr().out
    assert 'error x1  RuntimeError: model unavailable' in out and 'accuracy 0.0000' in out
