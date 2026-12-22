"""Live: the real agent and model against the real local Medplum, over the referral events in agents/intake/events.

Run with `uv run pytest -m e2e agents/intake -v`; the Medplum credentials come from the repo's .env. Tricky cases are xfail:
they record where the baseline breaks. Each case is one Logfire span, `e2e {file}`, with its expected and actual
outcome, when LOGFIRE_TOKEN or .logfire/ is present (run from the main checkout, which has .logfire/).
"""

import json
import os
import re
from pathlib import Path

import logfire
import pytest

from agents.intake import rules
from agents.intake.__main__ import trace_to_logfire
from agents.intake.agent import Deps, run_event
from agents.intake.medplum import Medplum, dotenv_settings
from agents.intake.models import load_event
from agents.intake.pdf import pdf_to_event

# Read at import, set only inside the live fixture: collection imports this module in offline runs too.
DOTENV = dotenv_settings()

EVENTS = Path(__file__).parents[1] / 'events'
EXPECTED = json.loads((Path(__file__).parent / 'expected.json').read_text())

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not (os.environ.get('MEDPLUM_BASE_URL') or DOTENV.get('MEDPLUM_BASE_URL')),
                       reason='needs MEDPLUM_BASE_URL in .env'),
    pytest.mark.skipif(not (Path.home() / '.codex' / 'auth.json').exists(), reason='needs `codex login`'),
]


@pytest.fixture(scope='module')
def deps():
    with pytest.MonkeyPatch.context() as env:
        for name, value in DOTENV.items():
            env.setenv(name, value)
        trace_to_logfire()  # same tracing as the CLI: sent when LOGFIRE_TOKEN or .logfire/ is present
        with Medplum.from_env() as ehr:
            yield Deps(ehr=ehr)


# Each referral twice: as typed JSON, and as the fax-like PDF read with OCR. Same expected answer.
CASES = [pytest.param(file.replace('.json', form), case, id=file.replace('.json', form),
                      marks=[pytest.mark.xfail(strict=False)] if case['kind'] == 'tricky' else [])
         for form in ('.json', '.pdf') for file, case in EXPECTED.items()]


@pytest.mark.parametrize(('file', 'case'), CASES)
def test_event(deps, file, case):
    with logfire.span('e2e {file}', file=file, kind=case['kind'], expected=case['outcome'],
                      aligned=False) as span:  # stays false if run_event raises
        load = pdf_to_event if file.endswith('.pdf') else load_event
        result = run_event(load(EVENTS / file), deps)
        span.set_attributes({'outcome': result.outcome, 'aligned': result.outcome == case['outcome']})
    print(f'\n{result.event_id}  {result.outcome}  {result.seconds:.1f}s  {result.cost_usd}  {result.tool_calls} tool calls')
    print(result.markdown)
    assert result.outcome == case['outcome'], result.markdown.splitlines()[0]
    if case['patient_id']:
        assert case['patient_id'] in result.markdown
    elif case['truth']['patient_id']:  # the event was built from this patient, but must not be matched to them
        assert case['truth']['patient_id'] not in result.markdown


HAPPY = 'fax-2026-12-21-0812.json'  # Aetna lumbar MRI with PT notes: the one READY case that takes every step
QUOTE = re.compile(r'\bp(\d+): ["“]([^"”]+)["”]')  # the model writes straight or curly quotes
CHECKED = re.compile(r'\s*[-*] \[[xX]\]')


class Recorder:
    """Wraps the EHR and records each call as (method, args, result)."""

    def __init__(self, ehr):
        self.ehr, self.calls = ehr, []

    def __getattr__(self, name):
        def call(*args):
            result = getattr(self.ehr, name)(*args)
            self.calls.append((name, args, result))
            return result
        return call


def squash(text: str) -> str:
    return ' '.join(text.split()).lower()


@pytest.mark.parametrize('trial', range(3))
def test_happy_path_steps(deps, monkeypatch, trial):
    """0812 in depth, three times: every step ran with the right inputs, and the summary's facts and quotes hold."""
    case, event = EXPECTED[HAPPY], load_event(EVENTS / HAPPY)
    ehr = Recorder(deps.ehr)
    rule_calls = []
    lookup = rules.payer_rule

    def spy(*args):  # returns its own result: tool calls can run in parallel threads
        rule = lookup(*args)
        rule_calls.append(rule)
        return rule
    monkeypatch.setattr(rules, 'payer_rule', spy)
    with logfire.span('e2e {file} trial {trial}', file=HAPPY, trial=trial):
        result = run_event(event, Deps(ehr=ehr))
    md = result.markdown
    print(f'\n{result.outcome}  {result.seconds:.1f}s  {result.tool_calls} tool calls\n{md}')

    assert result.outcome == 'READY', md.splitlines()[0]
    patient = case['patient_id']
    assert any(n == 'search_patients' and patient in str(r) for n, _, r in ehr.calls), 'patient search missing'
    assert ('get_coverage', (patient,)) in [(n, a) for n, a, _ in ehr.calls], 'coverage not checked for the patient'
    assert any(r['cpt'] == '72148' and r['payer'] == 'aetna' and r['requires_prior_auth'] for r in rule_calls), \
        f'Aetna 72148 rule not looked up: {rule_calls}'

    assert patient in md
    assert '72148' in md and 'aetna' in md.lower()
    assert any(CHECKED.match(line) and 'p3:' in line for line in md.splitlines()), 'PT note on p3 not cited'
    pages = {p.page: squash(p.text) for p in event.pages}
    quotes = QUOTE.findall(md)
    assert quotes, 'no quotes'
    for page, quote in quotes:
        for piece in filter(None, map(str.strip, re.split(r'…|\.\.\.', quote))):  # a shortened quote
            assert squash(piece) in pages.get(int(page), ''), f'p{page} does not contain "{quote}"'
