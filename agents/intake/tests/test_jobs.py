from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest

from agents.intake import jobs
from agents.intake.agent import Result
from agents.intake.models import Event

PDF = '/data/fax-1.pdf'
SHA = 'ab12'
READY = '# Referral: Maria Garcia, lumbar MRI — READY: submit\n\nbody'


def event(event_id: str = 'fax-1', received_at: str = '2026-12-21T08:12:00-05:00') -> Event:
    return Event.model_validate({
        'event_id': event_id, 'source': 'fax', 'received_at': received_at, 'sender': {'fax': '+1-555-0142'},
        'recipient': 'Northside Imaging', 'pages': [{'page': 1, 'text': "Patient: Maria O'Garcia"}]})


def result(outcome: str = 'READY') -> Result:
    return Result('fax-1', outcome, READY, 11.5, 0.0048, 3)


def test_init_db_again_keeps_the_rows(database):
    jobs.start_job(database, event(), PDF, SHA)
    jobs.init_db(database)
    assert len(jobs.list_jobs(database)) == 1


def test_parallel_first_runs_all_succeed(database):
    database.execute('DROP SCHEMA healthcare_intake CASCADE')

    def first_run(_):
        with jobs.connect() as conn:
            jobs.init_db(conn)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(first_run, range(6)))
    assert jobs.list_jobs(database) == []


def test_an_open_transaction_on_the_table_does_not_block_a_run(database):
    with jobs.connect() as reader, reader.transaction():
        jobs.list_jobs(reader)
        database.execute("SET lock_timeout = '1s'")
        jobs.init_db(database)


def test_only_the_owner_can_read(database):
    assert database.execute("SELECT relrowsecurity FROM pg_class WHERE oid = 'healthcare_intake.jobs'::regclass"
                            ).fetchone() == (True,)
    assert database.execute("SELECT count(*) FROM pg_policies WHERE schemaname = 'healthcare_intake'").fetchone() == (0,)
    assert database.execute("""SELECT count(*) FROM information_schema.role_table_grants
        WHERE table_schema = 'healthcare_intake' AND grantee <> current_user""").fetchone() == (0,)


def test_start_then_complete(database):
    job_id = jobs.start_job(database, event(), PDF, SHA)
    job = jobs.get_job(database, job_id)
    assert (job['status'], job['pdf_path'], job['completed_at']) == ('in_progress', PDF, None)
    assert job['started_at']
    assert Event.model_validate(job['event']) == event()

    jobs.complete_job(database, job_id, result())
    job = jobs.get_job(database, job_id)
    assert (job['status'], job['decision'], job['output_md']) == ('completed', 'ready', READY)
    assert (job['seconds'], job['cost_usd']) == (11.5, 0.0048)
    assert job['completed_at']


@pytest.mark.parametrize(('outcome', 'decision'), [
    ('NEEDS REVIEW', 'needs_review'), ('MISSING DOCUMENTS', 'missing_docs'), ('UNKNOWN', None)])
def test_decision(database, outcome, decision):
    job_id = jobs.start_job(database, event(), PDF, SHA)
    jobs.complete_job(database, job_id, result(outcome))
    assert jobs.get_job(database, job_id)['decision'] == decision


def test_running_again_replaces_the_row(database):
    first = jobs.start_job(database, event(), PDF, SHA)
    jobs.complete_job(database, first, result())

    assert jobs.start_job(database, event(received_at='2026-12-22T08:00:00-05:00'), '/data/again.pdf', SHA) == first

    [row] = jobs.list_jobs(database)
    assert row['event']['received_at'] == '2026-12-22T08:00:00-05:00'
    stale = ('decision', 'output_md', 'error', 'seconds', 'cost_usd', 'completed_at')
    job = jobs.get_job(database, first)
    assert (job['status'], job['pdf_path']) == ('in_progress', '/data/again.pdf')
    assert [job[name] for name in stale] == [None] * len(stale)

    jobs.fail_job(database, first, 'RuntimeError: rate limited')
    job = jobs.get_job(database, first)
    assert (job['status'], job['error']) == ('failed', 'RuntimeError: rate limited')
    assert job['completed_at']


def test_list_is_newest_received_first_across_time_zones(database):
    jobs.start_job(database, event('older', '2026-12-21T09:00:00-05:00'), PDF, SHA)
    jobs.start_job(database, event('newer', '2026-12-21T07:00:00-08:00'), PDF, SHA)
    rows = jobs.list_jobs(database)
    assert [row['event_id'] for row in rows] == ['newer', 'older']
    assert 'pages' not in rows[0]['event']


def test_unknown_job(database):
    assert jobs.get_job(database, '00000000-0000-0000-0000-000000000000') is None


def test_rejects_unknown_status(database):
    jobs.start_job(database, event(), PDF, SHA)
    with pytest.raises(psycopg.errors.CheckViolation):
        database.execute("UPDATE healthcare_intake.jobs SET status = 'done'")


def test_connect_without_url():
    with pytest.raises(jobs.Unavailable, match='DATABASE_URL is not set'):
        jobs.connect()


@pytest.mark.parametrize('url', ['postgresql://me:s3cret@localhost:1/db', 'postgres//me:s3cret@localhost'])
def test_connect_error_hides_the_url(monkeypatch, url):
    monkeypatch.setenv('DATABASE_URL', url)
    with pytest.raises(jobs.Unavailable) as error:
        jobs.connect()
    assert 's3cret' not in str(error.value) and 'localhost' not in str(error.value)
