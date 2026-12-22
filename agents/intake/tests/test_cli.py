import json
import warnings
from pathlib import Path

import pytest
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from pydantic_ai import Agent
from pydantic_ai.models.function import FunctionModel

from agents.intake.__main__ import main
from agents.intake.agent import Deps
from agents.intake.medplum import ENV_VARS, MedplumError
from agents.intake.models import load_event
from agents.intake.tests.fakes import FakeEhr, scripted_model

PATIENT = {'id': 'p1', 'name': 'Maria Garcia', 'birthdate': '1961-04-07', 'deceased': False}
READY = '# Referral: Maria Garcia, lumbar MRI — READY: SUBMIT PRIOR AUTH\n\n**Next action:** submit.'
REVIEW = '# Referral: Maria Garcia, lumbar MRI — NEEDS REVIEW: EHR DOWN\n\n**Next action:** retry.'
SEARCH = ('search_patients', {'name': 'Maria Garcia', 'birthdate': '1961-04-07'})


@pytest.fixture(autouse=True)
def quiet_logfire(monkeypatch, tmp_path):
    """main() configures Logfire for real: with no token it must send, print and warn nothing. Instrumentation is
    global, so undo it after each test."""
    monkeypatch.delenv('LOGFIRE_TOKEN', raising=False)
    monkeypatch.chdir(tmp_path)  # no .logfire/ credentials
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        yield
    Agent.instrument_all(False)
    HTTPXClientInstrumentor().uninstrument()


def write_event(folder, name: str, event_id: str) -> None:
    (folder / f'{name}.json').write_text(json.dumps({
        'event_id': event_id,
        'source': 'fax',
        'received_at': '2026-12-21T08:12:00-05:00',
        'sender': {'fax': '+1-555-0142', 'email': None},
        'recipient': 'Northside Imaging',
        'pages': [{'page': 1, 'text': 'Patient: Maria Garcia  DOB: 04/07/1961'}],
    }))


def deps(**kwargs) -> Deps:
    return Deps(ehr=FakeEhr([PATIENT], {}, **kwargs))


def test_run_folder_prints_and_saves(tmp_path, capsys):
    write_event(tmp_path, 'b', 'fax-2')
    write_event(tmp_path, 'a', 'fax-1')

    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model([SEARCH], READY))

    out = capsys.readouterr().out
    assert code == 0
    assert (tmp_path / 'a.md').read_text() == READY
    assert (tmp_path / 'b.md').read_text() == READY
    lines = out.splitlines()
    results = [line for line in lines if line.startswith('fax-')]
    assert [r.split('  ')[:2] for r in results] == [['fax-1', 'READY'], ['fax-2', 'READY']]  # sorted by file
    assert results[0].endswith('  $-  1 tool calls')
    assert READY.splitlines()[0] in lines
    assert lines[-1].startswith('2 events  READY 2  $-  mean ')


def test_run_pdf_keeps_the_json_summary(tmp_path, monkeypatch):
    write_event(tmp_path, 'a', 'fax-1')
    (tmp_path / 'a.md').write_text('from the json run')
    monkeypatch.setattr('agents.intake.__main__.pdf_to_event', lambda file: load_event(file.with_suffix('.json')))

    assert main(['run', str(tmp_path / 'a.pdf')], deps=deps(), model=scripted_model([SEARCH], READY)) == 0

    assert (tmp_path / 'a.pdf.md').read_text() == READY
    assert (tmp_path / 'a.md').read_text() == 'from the json run'


def test_run_skips_invalid_event(tmp_path, capsys):
    (tmp_path / 'a.json').write_text('{"event_id": "fax-0"}')
    write_event(tmp_path, 'b', 'fax-2')

    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], READY))

    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    error = next(line for line in lines if line.startswith(str(tmp_path / 'a.json')))
    assert error.split('  ')[1] == 'ERROR'
    assert 'source: Field required' in error
    assert any(line.startswith('fax-2  READY') for line in lines)
    assert not (tmp_path / 'a.md').exists()
    assert lines[-1].startswith('2 events  READY 1  ERROR 1')


def test_run_reports_medplum_error(tmp_path, capsys, monkeypatch):
    write_event(tmp_path, 'a', 'fax-1')

    # The EHR fails on the first tool call; the error goes back to the model, which still answers.
    code = main(['run', str(tmp_path / 'a.json')], deps=deps(error=MedplumError('503 down')),
                model=scripted_model([SEARCH], REVIEW))
    assert code == 0
    assert any(line.startswith('fax-1  NEEDS REVIEW') for line in capsys.readouterr().out.splitlines())

    # No Medplum settings: every event errors with the missing variable.
    write_event(tmp_path, 'b', 'fax-2')
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    code = main(['run', str(tmp_path)], model=scripted_model([], READY))
    errors = [line for line in capsys.readouterr().out.splitlines() if '  ERROR  ' in line]
    assert code == 1
    assert len(errors) == 2
    assert all(line.endswith('  ERROR  RuntimeError: Missing environment variable: ' + ', '.join(ENV_VARS))
               for line in errors)


def test_run_reports_model_error(tmp_path, capsys):
    write_event(tmp_path, 'a', 'fax-1')

    def broken(_messages, _info):
        raise RuntimeError('rate limited\nretry later')

    code = main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(broken))

    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    assert f'{tmp_path / "a.json"}  ERROR  RuntimeError: rate limited retry later' in lines


def test_run_reports_save_error(tmp_path, capsys, monkeypatch):
    write_event(tmp_path, 'a', 'fax-1')
    write_event(tmp_path, 'b', 'fax-2')
    real_write = Path.write_text

    def write_text(self, *args, **kwargs):
        if self.name == 'a.md':
            raise PermissionError('read-only')
        return real_write(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'write_text', write_text)
    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], READY))

    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    assert f'{tmp_path / "a.json"}  ERROR  PermissionError: read-only' in lines
    assert not any(line.startswith('fax-1  READY') for line in lines)
    assert (tmp_path / 'b.md').read_text() == READY
    assert lines[-1].startswith('2 events  READY 1  ERROR 1')
