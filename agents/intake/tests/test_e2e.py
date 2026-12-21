"""Live: the real agent and model against the real local Medplum, over the referral events in agents/intake/events.

Run with `uv run --env-file providers/medplum/.env.medplum pytest -m e2e agents/intake -v`. Tricky cases are xfail:
they record where the baseline breaks.
"""

import json
import os
from pathlib import Path

import pytest

from agents.intake.agent import Deps, run_event
from agents.intake.medplum import Medplum
from agents.intake.models import load_event

EVENTS = Path(__file__).parents[1] / 'events'
EXPECTED = json.loads((Path(__file__).parent / 'expected.json').read_text())

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not os.environ.get('MEDPLUM_BASE_URL'), reason='needs MEDPLUM_BASE_URL (.env.medplum)'),
    pytest.mark.skipif(not (Path.home() / '.codex' / 'auth.json').exists(), reason='needs `codex login`'),
]


@pytest.fixture(scope='module')
def deps():
    with Medplum.from_env() as ehr:
        yield Deps(ehr=ehr)


CASES = [pytest.param(file, case, id=file.removesuffix('.json'),
                      marks=[pytest.mark.xfail(strict=False)] if case['kind'] == 'tricky' else [])
         for file, case in EXPECTED.items()]


@pytest.mark.parametrize(('file', 'case'), CASES)
def test_event(deps, file, case):
    result = run_event(load_event(EVENTS / file), deps)
    print(f'\n{result.event_id}  {result.outcome}  {result.seconds:.1f}s  {result.cost_usd}  {result.tool_calls} tool calls')
    print(result.markdown)
    assert result.outcome == case['outcome'], result.markdown.splitlines()[0]
    if case['patient_id']:
        assert case['patient_id'] in result.markdown
    elif case['truth']['patient_id']:  # the event was built from this patient, but must not be matched to them
        assert case['truth']['patient_id'] not in result.markdown
