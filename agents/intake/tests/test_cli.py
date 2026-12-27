import json
import warnings
from contextlib import nullcontext
from pathlib import Path

import psycopg
import pytest
import uvicorn
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from pydantic_ai import Agent
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from agents.intake import jobs, pdf
from agents.intake.__main__ import main
from agents.intake.agent import Deps
from agents.intake.medplum import ENV_VARS, MedplumError
from agents.intake.models import Page
from agents.intake.tests.fakes import FakeEhr, scripted_model

PATIENT = {'id': 'p1', 'name': 'Maria Garcia', 'birthdate': '1961-04-07', 'deceased': False}
READY = '# Referral: Maria Garcia, lumbar MRI — READY: SUBMIT PRIOR AUTH\n\n**Next action:** submit.\n\nPatient/p1'
REVIEW = '# Referral: Maria Garcia, lumbar MRI — NEEDS REVIEW: EHR DOWN\n\n**Next action:** retry.'
SEARCH = ('search_patients', {'name': 'Maria Garcia', 'birthdate': '1961-04-07'})
LOOKUPS = [('get_coverage', {'patient_id': 'p1'}), ('payer_rule', {'payer': 'Medicare', 'procedure': '72148'})]
MEDICARE = {'id': 'c1', 'payer': 'Medicare', 'member_id': 'M-1', 'status': 'active', 'start': '2026-01-01', 'end': None}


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


@pytest.fixture(autouse=True)
def fake_ocr(monkeypatch):
    """Every PDF reads as one page, without pdfium or Tesseract."""
    monkeypatch.setattr(pdf, 'draw_page', lambda _pdf, n, *_dpis: [n] if n == 1 else None)
    monkeypatch.setattr(pdf, 'read_page', lambda _drawings, n: Page(page=n, text='Patient: Maria Garcia  DOB: 04/07/1961'))


def write_event(folder, name: str, event_id: str) -> None:
    (folder / f'{name}.json').write_text(json.dumps({
        'event_id': event_id,
        'source': 'fax',
        'received_at': '2026-12-21T08:12:00-05:00',
        'sender': {'fax': '+1-555-0142', 'email': None},
        'recipient': 'Northside Imaging',
    }))
    (folder / f'{name}.pdf').touch()


def deps(**kwargs) -> Deps:
    return Deps(ehr=FakeEhr([PATIENT], {'p1': [MEDICARE]}, **kwargs))


def test_run_folder_prints_and_saves(tmp_path, capsys):
    write_event(tmp_path, 'b', 'fax-2')
    write_event(tmp_path, 'a', 'fax-1')

    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model(LOOKUPS, READY))

    out = capsys.readouterr().out
    assert code == 0
    assert (tmp_path / 'a.md').read_text() == READY
    assert (tmp_path / 'b.md').read_text() == READY
    lines = out.splitlines()
    results = [line for line in lines if line.startswith('fax-')]
    assert [r.split('  ')[:2] for r in results] == [['fax-1', 'READY'], ['fax-2', 'READY']]  # sorted by file
    assert results[0].endswith('  $-  2 tool calls')
    assert READY.splitlines()[0] in lines
    assert lines[-1].startswith('2 events  READY 2  $-  mean ')


def test_refused_ready_is_an_error(tmp_path, capsys):
    write_event(tmp_path, 'a', 'fax-1')
    write_event(tmp_path, 'b', 'fax-2')

    # READY with no lookups is refused three times for fax-1; fax-2 is then sent to review.
    code = main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(
        lambda messages, _info: ModelResponse(parts=[TextPart(READY if 'fax-1' in str(messages[0]) else REVIEW)])))

    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    [error] = [line for line in lines if '  ERROR  ' in line]
    assert error.startswith(f'{tmp_path / "a.json"}  ERROR  UnexpectedModelBehavior')
    assert not any('Traceback' in line or line.startswith('fax-1') for line in lines)
    assert not (tmp_path / 'a.md').exists()
    assert (tmp_path / 'b.md').read_text() == REVIEW
    assert lines[-1].startswith('2 events  NEEDS REVIEW 1  ERROR 1')


def broken(_messages, _info):
    raise RuntimeError('rate limited')


@pytest.mark.parametrize('before', ['', 'Here is the summary.\n\n'])
def test_a_failed_rerun_removes_the_old_summary(tmp_path, before):
    write_event(tmp_path, 'a', 'fax-1')
    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model(LOOKUPS, before + READY)) == 0
    assert (tmp_path / 'a.md').exists()

    assert main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(broken)) == 1

    assert not (tmp_path / 'a.md').exists()


def test_missing_ehr_settings_remove_old_summaries(tmp_path, monkeypatch):
    for name in ('a', 'b'):
        write_event(tmp_path, name, name)
        (tmp_path / f'{name}.md').write_text(READY)
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    assert main(['run', str(tmp_path)]) == 1

    assert not list(tmp_path.glob('*.md'))


@pytest.mark.parametrize(('given', 'name', 'text'), [('notes.pdf', 'notes.md', '# My notes'), ('a.md', 'a.md', READY)])
def test_a_mistyped_path_removes_nothing(tmp_path, given, name, text):
    (tmp_path / name).write_text(text)

    assert main(['run', str(tmp_path / given)], deps=deps(), model=FunctionModel(broken)) == 1

    assert (tmp_path / name).read_text() == text


@pytest.mark.parametrize('name', ['a.json', 'a.pdf'])
def test_either_file_runs_the_event(tmp_path, name):
    write_event(tmp_path, 'a', 'fax-1')

    assert main(['run', str(tmp_path / name)], deps=deps(), model=scripted_model([SEARCH], REVIEW)) == 0

    assert (tmp_path / 'a.md').read_text() == REVIEW
    assert not (tmp_path / 'a.pdf.md').exists()


@pytest.mark.parametrize(('given', 'missing'), [('a.json', 'a.pdf'), ('a.pdf', 'a.json')])
def test_missing_partner_file(tmp_path, capsys, given, missing):
    write_event(tmp_path, 'a', 'fax-1')
    (tmp_path / missing).unlink()

    assert main(['run', str(tmp_path / given)], deps=deps(), model=scripted_model([], REVIEW)) == 1

    [error] = [line for line in capsys.readouterr().out.splitlines() if '  ERROR  ' in line]
    assert missing in error


@pytest.mark.parametrize('name', ['b.pdf', 'b.PDF'])
def test_a_folder_reports_a_pdf_without_its_json(tmp_path, capsys, name):
    write_event(tmp_path, 'a', 'fax-1')
    (tmp_path / name).touch()

    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW)) == 1

    lines = capsys.readouterr().out.splitlines()
    [error] = [line for line in lines if '  ERROR  ' in line]
    assert error.startswith(str(tmp_path / name)) and 'b.json' in error
    assert lines[-1].startswith('2 events  NEEDS REVIEW 1  ERROR 1')  # a.json and a.pdf are one


def test_a_folder_without_events_is_not_a_success(tmp_path, capsys):
    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW)) == 1

    assert capsys.readouterr().out.startswith('0 events')


def test_run_skips_invalid_event(tmp_path, capsys):
    (tmp_path / 'a.json').write_text('{"event_id": "fax-0"}')
    (tmp_path / 'a.pdf').touch()
    write_event(tmp_path, 'b', 'fax-2')

    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW))

    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    error = next(line for line in lines if line.startswith(str(tmp_path / 'a.json')))
    assert error.split('  ')[1] == 'ERROR'
    assert 'source: Field required' in error
    assert any(line.startswith('fax-2  NEEDS REVIEW') for line in lines)
    assert not (tmp_path / 'a.md').exists()
    assert lines[-1].startswith('2 events  NEEDS REVIEW 1  ERROR 1')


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
    code = main(['run', str(tmp_path)], model=scripted_model([], REVIEW))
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
    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW))

    lines = capsys.readouterr().out.splitlines()
    assert code == 1
    assert f'{tmp_path / "a.json"}  ERROR  PermissionError: read-only' in lines
    assert not any(line.startswith('fax-1  NEEDS REVIEW') for line in lines)
    assert (tmp_path / 'b.md').read_text() == REVIEW
    assert lines[-1].startswith('2 events  NEEDS REVIEW 1  ERROR 1')


# --- jobs for the viewer ---

class DeadConnection:
    """A connection whose every query fails; `closed` says whether the server dropped it."""

    def __init__(self, closed: bool):
        self.closed = closed

    def execute(self, *_args):
        raise psycopg.OperationalError('server closed the connection')

    def close(self):
        pass


def job_rows(conn) -> list[dict]:
    return [jobs.get_job(conn, row['id']) for row in jobs.list_jobs(conn)]


def test_fake_deps_never_open_the_database(tmp_path, monkeypatch):
    write_event(tmp_path, 'a', 'fax-1')
    monkeypatch.setenv('DATABASE_URL', 'postgresql://live.example/db')
    monkeypatch.setattr(psycopg, 'connect', lambda *_a, **_k: pytest.fail('opened the database'))

    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW)) == 0


def test_run_records_jobs(tmp_path, database):
    write_event(tmp_path, 'a', 'fax-1')
    (tmp_path / 'b.json').write_text('{"event_id": "fax-0"}')  # not an event: no job
    (tmp_path / 'b.pdf').touch()
    seen = []

    def model(_messages, _info):
        seen.extend(job_rows(database))
        return ModelResponse(parts=[TextPart(REVIEW)])

    assert main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(model), connect=jobs.connect) == 1

    assert [row['status'] for row in seen] == ['in_progress']
    [job] = job_rows(database)
    assert [job[k] for k in ('event_id', 'status', 'decision', 'output_md')] == [
        'fax-1', 'completed', 'needs_review', REVIEW]
    assert job['seconds'] >= 0


@pytest.mark.parametrize('name', ['a.json', 'a.pdf'])
def test_run_records_the_absolute_pdf_path(tmp_path, database, monkeypatch, name):
    write_event(tmp_path, 'a', 'fax-1')
    monkeypatch.chdir(tmp_path)

    main(['run', name], deps=deps(), model=scripted_model([], REVIEW), connect=jobs.connect)

    assert job_rows(database)[0]['pdf_path'] == str((tmp_path / 'a.pdf').resolve())


def test_run_records_a_failure(tmp_path, database):
    write_event(tmp_path, 'a', 'fax-1')

    def broken(_messages, _info):
        raise RuntimeError('rate limited\nretry later')

    assert main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(broken), connect=jobs.connect) == 1

    [job] = job_rows(database)
    assert (job['status'], job['error']) == ('failed', 'RuntimeError: rate limited retry later')


def test_ctrl_c_marks_the_job_cancelled(tmp_path, database):
    write_event(tmp_path, 'a', 'fax-1')

    def interrupted(_messages, _info):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(interrupted), connect=jobs.connect)

    assert job_rows(database)[0]['status'] == 'cancelled'


def test_summary_the_database_refuses_fails_the_job(tmp_path, database):
    write_event(tmp_path, 'a', 'fax-1')

    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW + '\0'),
                connect=jobs.connect) == 0  # Postgres text can't hold a NUL

    assert job_rows(database)[0]['status'] == 'failed'


def test_summary_file_not_saved_keeps_the_job(tmp_path, database):
    write_event(tmp_path, 'a', 'fax-1')
    (tmp_path / 'a.md').mkdir()

    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW), connect=jobs.connect) == 1

    assert [job_rows(database)[0][k] for k in ('status', 'output_md', 'error')] == ['completed', REVIEW, None]


def test_recording_resumes_after_an_outage(tmp_path, database, capsys):
    write_event(tmp_path, 'a', 'fax-1')
    write_event(tmp_path, 'b', 'fax-2')
    outcomes = iter([jobs.Unavailable('down'), None])

    def connect():
        if error := next(outcomes):
            raise error
        return jobs.connect()

    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW), connect=connect) == 0

    assert [row['event_id'] for row in job_rows(database)] == ['fax-2']
    assert 'fax-1 not recorded' in capsys.readouterr().out


def test_connection_dropped_during_the_agent_call(tmp_path, database, capsys):
    write_event(tmp_path, 'a', 'fax-1')
    opened = []

    def connect():
        opened.append(jobs.connect())
        return opened[-1]

    def slow(_messages, _info):
        database.execute('SELECT pg_terminate_backend(%s)', [opened[0].info.backend_pid])
        return ModelResponse(parts=[TextPart(REVIEW)])

    assert main(['run', str(tmp_path)], deps=deps(), model=FunctionModel(slow), connect=connect) == 0

    assert [row['status'] for row in job_rows(database)] == ['completed']
    assert len(opened) == 2
    assert 'not recorded' not in capsys.readouterr().out


def test_database_down_for_good_mid_run(tmp_path, capsys, monkeypatch):
    write_event(tmp_path, 'a', 'fax-1')
    write_event(tmp_path, 'b', 'fax-2')
    monkeypatch.setattr(jobs, 'init_db', lambda conn: None)
    monkeypatch.setattr(jobs, 'start_job', lambda *_args: 'job-1')
    connections = iter([DeadConnection(closed=True)])

    def connect():
        try:
            return next(connections)
        except StopIteration:
            raise jobs.Unavailable("can't reach the database") from None

    assert main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW), connect=connect) == 0

    out = capsys.readouterr().out
    assert (tmp_path / 'a.md').read_text() == (tmp_path / 'b.md').read_text() == REVIEW
    assert 'fax-1 not recorded' in out and 'fax-2 not recorded' in out


def test_a_failed_write_does_not_stop_the_run(tmp_path, capsys, monkeypatch):
    write_event(tmp_path, 'a', 'fax-1')
    monkeypatch.setattr(jobs, 'init_db', lambda conn: None)

    code = main(['run', str(tmp_path)], deps=deps(), model=scripted_model([], REVIEW),
                connect=lambda: DeadConnection(closed=False))

    out = capsys.readouterr().out
    assert code == 0
    assert (tmp_path / 'a.md').read_text() == REVIEW
    assert out.count('not recorded') == 1 and 'OperationalError' in out


def test_run_without_database_url(tmp_path, capsys, monkeypatch):
    """The real path: main() builds the EHR and opens the database itself."""
    write_event(tmp_path, 'a', 'fax-1')
    monkeypatch.setattr('agents.intake.__main__.Medplum.from_env', lambda: nullcontext())

    assert main(['run', str(tmp_path)], model=scripted_model([], REVIEW)) == 0

    out = capsys.readouterr().out
    assert out.count('DATABASE_URL is not set') == 1
    assert (tmp_path / 'a.md').read_text() == REVIEW


def test_there_is_no_command_that_publishes_referrals(tmp_path):
    with pytest.raises(SystemExit):
        main(['export', str(tmp_path / 'site')])


def test_serve_is_local_only_and_needs_no_medplum(monkeypatch):
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    calls = []
    monkeypatch.setattr(uvicorn, 'run', lambda app, **kwargs: calls.append((app, kwargs)))

    assert main(['serve']) == 0
    assert main(['serve', '--port', '9000']) == 0

    assert calls == [('agents.intake.server:app', {'host': '127.0.0.1', 'port': port}) for port in (8010, 9000)]
