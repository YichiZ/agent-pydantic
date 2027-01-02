from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from uuid import UUID, uuid4

import psycopg
import pytest

from agents.intake import jobs
from agents.intake.agent import Result
from agents.intake.hosted import store
from agents.intake.models import Event

PDF, SHA = '/app/events/fax-1.pdf', 'ab12'
READY = '# Referral: Maria Garcia, lumbar MRI — READY: submit\n\nbody'
OUTPUT = asdict(Result('fax-1', 'READY', READY, 11.5, 0.0048, 3))
UNKNOWN = UUID(int=0)


def event(event_id: str = 'fax-1', text: str = 'Patient: Maria Garcia', day: int = 21) -> Event:
    return Event.model_validate({
        'event_id': event_id, 'source': 'fax', 'received_at': f'2026-12-{day}T08:12:00-05:00',
        'sender': {'fax': '+1-555-0142'}, 'recipient': 'Northside Imaging', 'pages': [{'page': 1, 'text': text}]})


def result(owner, event_id: str = 'fax-1', outcome: str = 'READY', markdown: str = READY, **fields) -> dict:
    """A finished row of healthcare_intake.jobs."""
    job_id = jobs.start_job(owner, event(event_id, **fields), PDF, SHA)
    jobs.complete_job(owner, job_id, Result(event_id, outcome, markdown, 11.5, 0.0048, 3))
    return jobs.get_job(owner, job_id)


def new_run(conn, visitor: str = 'ann', event_id: str = 'fax-1') -> UUID:
    return store.create_run(conn, event_id, PDF, SHA, visitor)


def count(conn, table: str) -> int:
    return conn.execute(f'SELECT count(*) FROM intake_public.{table}').fetchone()[0]


def in_parallel(times: int, call) -> list:
    """What `call(conn)` returned, or its LimitReached, for that many calls at once, each on its own connection."""
    def one(_):
        with jobs.connect() as conn:
            try:
                return call(conn)
            except store.LimitReached as e:
                return e

    with ThreadPoolExecutor(times) as pool:
        return list(pool.map(one, range(times)))


def accepted(results: list) -> list:
    return [r for r in results if not isinstance(r, store.LimitReached)]


# Rights

def test_init_again_keeps_the_rows(database, public_database):
    new_run(public_database)
    store.init(database)
    assert count(public_database, 'jobs') == 1


def test_the_servers_login_reads_nothing_else(database, public_database):
    database.execute('DROP SCHEMA IF EXISTS intake_test_other CASCADE; CREATE SCHEMA intake_test_other; '
                     'CREATE TABLE intake_test_other.notes (id int)')
    try:
        for table in ('healthcare_intake.jobs', 'intake_test_other.notes'):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='permission denied'):
                public_database.execute(f'SELECT * FROM {table}')
    finally:
        database.execute('DROP SCHEMA intake_test_other CASCADE')


def test_only_the_servers_login_is_let_in(database, public_database):
    tables = database.execute("""SELECT relname, relrowsecurity FROM pg_class
        WHERE relnamespace = 'intake_public'::regnamespace AND relkind = 'r'""").fetchall()
    assert dict(tables) == dict.fromkeys(
        ('jobs', 'job_steps', 'chats', 'chat_messages', 'usage', 'staff', 'reviews'), True)
    policies = database.execute("SELECT tablename, roles::text[] FROM pg_policies WHERE schemaname = 'intake_public'")
    assert sorted(policies) == sorted((name, [store.APP_ROLE]) for name, _ in tables)
    grantees = database.execute("""SELECT DISTINCT grantee FROM information_schema.role_table_grants
        WHERE table_schema = 'intake_public' AND grantee <> current_user""").fetchall()
    assert grantees == [(store.APP_ROLE,)]


def test_the_servers_login_cannot_change_staff_or_delete_reviews(database, public_database):
    rights = {'jobs': 'DELETE INSERT SELECT UPDATE', 'usage': 'DELETE INSERT SELECT UPDATE', 'staff': 'SELECT',
              'reviews': 'INSERT SELECT UPDATE'}
    database.execute(f'GRANT ALL ON intake_public.staff TO {store.APP_ROLE}')
    store.init(database)  # again, which also takes back what was too much
    for table, expected in rights.items():
        assert database.execute("""SELECT string_agg(privilege_type, ' ' ORDER BY privilege_type)
            FROM information_schema.role_table_grants WHERE table_schema = 'intake_public' AND table_name = %s
              AND grantee = %s""", (table, store.APP_ROLE)).fetchone() == (expected,)
    for change in ("INSERT INTO intake_public.staff (user_id, name) VALUES (gen_random_uuid(), 'x')",
                   'UPDATE intake_public.staff SET active = true', 'DELETE FROM intake_public.staff',
                   'DELETE FROM intake_public.reviews', 'TRUNCATE intake_public.reviews'):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            public_database.execute(change)


def test_init_adds_the_queues_tables_to_an_older_schema(database, public_database):
    job_id = new_run(public_database)
    database.execute('DROP TABLE intake_public.reviews, intake_public.staff')
    store.init(database)
    assert count(public_database, 'staff') == count(public_database, 'reviews') == 0
    assert store.get_run(public_database, job_id)


@pytest.mark.parametrize(('table', 'column'), [
    ('reviews', 'closed_by'), ('staff', 'role'), ('jobs', 'visitor'), ('reviews', 'closed_at')])
def test_init_names_a_missing_column_and_changes_nothing(database, public_database, table, column):
    database.execute(f'ALTER TABLE intake_public.{table} DROP COLUMN {column}; DROP TABLE intake_public.chat_messages')
    with pytest.raises(store.MissingColumns, match=rf'missing in schema intake_public: {table}\.{column}\. Add'):
        store.init(database)
    assert database.execute("""SELECT to_regclass('intake_public.chat_messages'),
        to_regnamespace('intake_public_expected')""").fetchone() == (None, None)


# Published results

def test_publish_keeps_the_job_and_replaces_it_by_event(database, public_database):
    job = result(database)
    assert store.publish(public_database, job) == job['id']
    run = store.get_run(public_database, job['id'])
    assert {name: run[name] for name in job} == job
    assert (run['visitor'], run['steps']) == (None, [])

    again = result(database, outcome='NEEDS REVIEW')
    assert store.publish(public_database, again) == job['id']
    moved = again | {'id': uuid4()}  # the source table was rebuilt
    assert store.publish(public_database, moved) == moved['id']
    assert count(public_database, 'jobs') == 1
    assert store.get_run(public_database, moved['id'])['decision'] == 'needs_review'


def test_published_events_are_unique_and_visitors_runs_are_not(database, public_database):
    job = result(database)
    store.publish(public_database, job)
    assert len({new_run(public_database), new_run(public_database), job['id']}) == 3
    with pytest.raises(psycopg.errors.UniqueViolation):
        public_database.execute("INSERT INTO intake_public.jobs (event_id, pdf_path, pdf_sha256) "
                                "VALUES ('fax-1', '', '')")


def test_find(database, public_database):
    king = '# Referral: Ethan King, lumbar MRI — NEEDS REVIEW: call the clinic\n\nbody'
    store.publish(public_database, result(database, text='Insurer: 100% Aetna\nLiving with asthma, smoking'))
    store.publish(public_database, result(database, 'fax-2', 'NEEDS REVIEW', king, text='Insurer:\nCigna', day=22))
    new_run(public_database)

    def found(text: str, decision: str | None = None) -> list[str]:
        total, rows = store.find(public_database, text, decision)
        assert total == len(rows)
        return [row['event_id'] for row in rows]

    assert found('') == ['fax-2', 'fax-1']  # newest first, and never the visitor's run
    assert found('', 'needs_review') == ['fax-2']
    assert found('king') == ['fax-2']  # not "smoking"
    assert found("lumbar, ETHAN (King)") == ['fax-2']
    assert found('cigna') == ['fax-2']  # only on the page, first on its line
    assert found('lumbar', 'ready') == ['fax-1']
    assert found('ethan aetna') == found('.*\x00nobody') == []
    _, [row] = store.find(public_database, 'king', None)
    assert (row['output_md'], 'pages' in row['event'], 'total' in row) == (king, False, False)


def test_find_counts_what_it_leaves_out(database, public_database, monkeypatch):
    monkeypatch.setattr(store, 'MAX_FOUND', 1)
    for name in ('fax-1', 'fax-2'):
        store.publish(public_database, result(database, name))
    total, rows = store.find(public_database, 'maria', None)
    assert (total, len(rows)) == (2, 1)


# A run

def test_a_run_from_start_to_finish(public_database):
    job_id = new_run(public_database)
    run = store.get_run(public_database, job_id)
    assert (run['status'], run['visitor'], run['event'], run['steps']) == ('pending', 'ann', None, [])

    assert store.begin_step(public_database, job_id, 'read') is None
    run = store.get_run(public_database, job_id)
    assert (run['status'], run['current_step']) == ('in_progress', 'read')
    assert run['started_at'] and not run['steps'][0]['finished_at']
    store.set_event(public_database, job_id, event())
    store.end_step(public_database, job_id, 'read', {})
    assert store.begin_step(public_database, job_id, 'read') == {}
    store.begin_step(public_database, job_id, 'agent')
    store.end_step(public_database, job_id, 'agent', OUTPUT, 0.0048)
    assert store.finish(public_database, job_id, OUTPUT) is True

    run = store.get_run(public_database, job_id)
    assert Event.model_validate(run['event']) == event()
    assert (run['status'], run['decision'], run['output_md'], run['seconds'], run['cost_usd'], run['current_step']) == (
        'completed', 'ready', READY, 11.5, 0.0048, None)
    assert run['completed_at']
    assert [(s['step'], s['attempts'], s['cost_usd']) for s in run['steps']] == [
        ('read', 1, None), ('agent', 1, 0.0048)]
    assert all(s['finished_at'] for s in run['steps'])


def test_a_saved_answer_is_never_failed(public_database):
    job_id = new_run(public_database)
    store.begin_step(public_database, job_id, 'agent')
    store.end_step(public_database, job_id, 'agent', OUTPUT, 0.0048)
    assert store.fail(public_database, job_id, 'The run could not be finished.') is True
    run = store.get_run(public_database, job_id)
    assert (run['status'], run['output_md'], run['error']) == ('completed', READY, None)
    assert store.fail(public_database, job_id, 'Again.') is False


def test_a_step_started_twice_counts_attempts_until_it_is_saved(public_database):
    job_id = new_run(public_database)
    assert store.begin_step(public_database, job_id, 'agent') is None
    assert store.begin_step(public_database, job_id, 'agent') is None
    store.end_step(public_database, job_id, 'agent', OUTPUT, 0.0048)
    assert store.begin_step(public_database, job_id, 'agent') == OUTPUT
    store.end_step(public_database, job_id, 'agent', {'outcome': 'late'})  # a lost attempt that kept running
    [step] = store.get_run(public_database, job_id)['steps']
    assert (step['attempts'], step['output'], step['cost_usd']) == (2, OUTPUT, 0.0048)


def test_a_job_ends_once(public_database):
    failed, done = new_run(public_database), new_run(public_database)
    assert store.fail(public_database, failed, 'It could not be read.') is True
    before = store.get_run(public_database, failed)
    assert (before['status'], before['error']) == ('failed', 'It could not be read.')
    assert before['completed_at']
    assert store.finish(public_database, failed, OUTPUT) is False
    store.begin_step(public_database, failed, 'agent')
    assert store.get_run(public_database, failed) | {'steps': []} == before

    assert store.finish(public_database, done, OUTPUT) is True
    assert store.fail(public_database, done, 'late') is False
    assert store.get_run(public_database, done)['status'] == 'completed'
    assert store.finish(public_database, UNKNOWN, OUTPUT) is False


def test_unknown_run(public_database):
    assert store.get_run(public_database, UNKNOWN) is None


@pytest.mark.parametrize('visitor', [None, ''])
def test_a_run_needs_a_visitor(public_database, visitor):
    with pytest.raises(ValueError, match='visitor'):  # without one the row would be a published result
        new_run(public_database, visitor)


# Limits

def test_a_visitors_runs_a_day_are_limited(public_database, monkeypatch):
    assert store.RUNS_PER_DAY == 100
    monkeypatch.setattr(store, 'RUNS_PER_DAY', 5)  # each parallel run needs its own connection
    results = in_parallel(12, new_run)
    assert len(accepted(results)) == 5 == count(public_database, 'jobs')
    with pytest.raises(store.LimitReached, match='5 runs'):
        new_run(public_database)
    new_run(public_database, 'bob')


def test_a_visitors_31st_question_is_refused(public_database):
    results = in_parallel(35, lambda conn: store.reserve(conn, 'ann', 'chat', 0.01))
    assert len(accepted(results)) == store.QUESTIONS_PER_DAY == 30
    with pytest.raises(store.LimitReached, match='30 questions'):
        store.reserve(public_database, 'ann', 'chat', 0.01)
    store.reserve(public_database, 'bob', 'chat', 0.01)
    store.reserve(public_database, 'ann', 'run', 0.01)


def test_parallel_reservations_stay_under_the_days_total(public_database):
    results = in_parallel(20, lambda conn: store.reserve(conn, str(uuid4()), 'run', 0.45))
    assert len(accepted(results)) == 11
    assert float(public_database.execute('SELECT sum(reserved_usd) FROM intake_public.usage').fetchone()[0]) == 4.95
    store.reserve(public_database, 'ann', 'chat', 0.05)  # exactly $5
    with pytest.raises(store.Busy):
        store.reserve(public_database, 'bob', 'chat', 0.001)


def test_retries_reserve_money_and_do_not_count_as_runs(public_database):
    for _ in range(10):
        store.reserve(public_database, 'ann', 'run', 0.1)
    for _ in range(5):
        new_run(public_database)
    assert count(public_database, 'usage') == 10


def test_a_reservation_counts_in_full_until_settled(public_database):
    first = store.reserve(public_database, 'ann', 'run', 1.5)
    with pytest.raises(store.LimitReached):
        store.reserve(public_database, 'ann', 'run', 0.01)
    store.settle(public_database, first, None)  # unknown cost
    with pytest.raises(store.LimitReached):
        store.reserve(public_database, 'ann', 'run', 0.01)
    store.settle(public_database, first, 0.006)
    store.reserve(public_database, 'ann', 'run', 1.4)


@pytest.mark.parametrize('usd', [-1, float('nan'), float('inf')])
def test_a_broken_cost_cannot_free_money(public_database, usd):
    with pytest.raises((psycopg.errors.CheckViolation, store.LimitReached)):
        store.reserve(public_database, 'ann', 'run', usd)
    usage_id = store.reserve(public_database, 'ann', 'run', 1)
    with pytest.raises(psycopg.errors.CheckViolation):
        store.settle(public_database, usage_id, usd)


@pytest.mark.parametrize('zone', ['Pacific/Kiritimati', 'Pacific/Honolulu'])
def test_yesterday_in_utc_does_not_count(public_database, zone):
    public_database.execute(f"SET TIME ZONE '{zone}'")
    for _ in range(5):
        new_run(public_database)
    for _ in range(30):
        store.reserve(public_database, 'ann', 'chat', 0.04)
    assert public_database.execute("SELECT DISTINCT day = (now() AT TIME ZONE 'utc')::date FROM intake_public.usage"
                                   ).fetchall() == [(True,)]
    public_database.execute("UPDATE intake_public.jobs "
                            "SET created_at = date_trunc('day', now(), 'UTC') - interval '1 minute'")
    public_database.execute('UPDATE intake_public.usage SET day = day - 1')
    new_run(public_database)
    store.reserve(public_database, 'ann', 'chat', 1.5)


# Chats and deletion

def test_chat_history(public_database):
    chat = store.create_chat(public_database, 'ann')
    assert (store.load_messages(public_database, chat, 'ann'), store.count_turns(public_database, chat)) == ([], 0)
    assert store.append_turn(public_database, chat, [{'q': 1}, {'a': 1}], {'paragraphs': []}, 0.01) == 1
    assert store.append_turn(public_database, chat, [{'q': 2}], {'not_found': True}) == 2
    assert store.load_messages(public_database, chat, 'ann') == [{'q': 1}, {'a': 1}, {'q': 2}]
    assert store.count_turns(public_database, chat) == 2
    assert store.load_messages(public_database, UNKNOWN, 'ann') is None
    assert store.load_messages(public_database, chat, 'bob') is None
    assert store.load_messages(public_database, store.create_chat(public_database, 'ann'), 'ann') == []


def test_two_answers_at_once_are_both_kept(public_database):
    chat = store.create_chat(public_database, 'ann')
    turns = in_parallel(8, lambda conn: store.append_turn(conn, chat, [{}], {}))
    assert sorted(turns) == list(range(1, 9))


def test_a_new_run_deletes_old_runs_and_chats_but_never_published_ones(database, public_database):
    store.publish(public_database, result(database))
    old, chat = new_run(public_database), store.create_chat(public_database, 'ann')
    store.begin_step(public_database, old, 'read')
    store.append_turn(public_database, chat, [{}], {})
    for table in ('jobs', 'chats'):
        public_database.execute(f"UPDATE intake_public.{table} SET created_at = now() - interval '29 days'")
    store.delete_old(public_database)
    assert (count(public_database, 'jobs'), count(public_database, 'chats')) == (2, 1)

    for table in ('jobs', 'chats'):
        public_database.execute(f"UPDATE intake_public.{table} SET created_at = now() - interval '31 days'")
    store.reserve(public_database, 'v1', 'chat', 0.01)
    public_database.execute("UPDATE intake_public.usage SET created_at = now() - interval '31 days'")
    kept = new_run(public_database)
    ids = {row[0] for row in public_database.execute('SELECT id FROM intake_public.jobs WHERE visitor IS NOT NULL')}
    assert ids == {kept}
    assert [count(public_database, t) for t in ('jobs', 'job_steps', 'chats', 'chat_messages', 'usage')] == [2, 0, 0, 0, 0]
