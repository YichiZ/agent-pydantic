"""Offline checks of the edge-case evals: the case files, and that only a trial that is right for the right reason passes."""

import asyncio
import json
from types import SimpleNamespace

import pypdf
import pytest

from agents.intake.agent import OUTCOMES, Deps
from agents.intake.evals import __main__ as evals
from agents.intake.evals import make_faxes
from agents.intake.medplum import MedplumError
from agents.intake.models import load_metadata
from agents.intake.tests.fakes import FakeEhr

CASES = evals.load_cases()


def test_thirty_distinct_cases():
    assert len(CASES) == len({c['name'] for c in CASES}) == len({c['event_id'] for c in CASES}) == 30
    assert all('NEEDS REVIEW' in c['accept'] and set(c['accept']) <= set(OUTCOMES) for c in CASES)


@pytest.mark.parametrize('case', CASES, ids=lambda c: c['name'])
def test_fax_matches_its_case(case):
    path = evals.HERE / 'faxes' / f'{case["event_id"]}.pdf'
    pages = pypdf.PdfReader(path).pages

    assert load_metadata(path.with_suffix('.json')).event_id == case['event_id']
    assert len(pages) == len(case['pages'])
    assert ''.join(page.extract_text() for page in pages).strip() == ''  # an image, like a real fax


def test_no_fax_is_older_than_its_case():
    """If this fails: uv run python -m agents.intake.evals.make_faxes"""
    assert json.loads(make_faxes.DIGESTS.read_text()) == {c['event_id']: make_faxes.digest(c) for c in CASES}


@pytest.mark.parametrize(('outcome', 'flagged', 'handled'), [
    ('NEEDS REVIEW', True, True),
    ('NEEDS REVIEW', False, False),  # right outcome, wrong reason
    ('READY', True, False),  # mentions the problem but clears the referral anyway
])
def test_grading(monkeypatch, outcome, flagged, handled):
    async def judge(*_):
        return SimpleNamespace(pass_=flagged, reason='')
    monkeypatch.setattr(evals, 'judge_output', judge)
    ctx = SimpleNamespace(name='x', output=SimpleNamespace(markdown='', outcome=outcome),
                          metadata={'accept': ['NEEDS REVIEW'], 'problem': 'x'})

    assert asyncio.run(evals.HandlesEdgeCase().evaluate(ctx))['handled'] is handled


def test_a_crash_is_an_error_not_a_failed_trial():
    crash = SimpleNamespace(source_case_name='a', name='a [1/1]', error_message='EHR down')

    assert evals.summarise(SimpleNamespace(cases=[], failures=[crash])) == {'a': [{'error': 'EHR down'}]}


def test_an_ehr_failure_is_an_error_even_though_the_agent_carries_on(monkeypatch):
    def agent(_event, deps):
        with pytest.raises(MedplumError):
            deps.ehr.search_patients('Erdman', '1982-03-05')
        return 'NEEDS REVIEW: EHR unavailable'
    monkeypatch.setattr(evals, 'run_event', agent)

    with pytest.raises(MedplumError):
        evals.run_trial(None, Deps(ehr=FakeEhr([], {}, error=MedplumError('500'))))
