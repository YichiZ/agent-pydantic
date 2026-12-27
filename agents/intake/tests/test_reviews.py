"""The work queue's rules, against a local Postgres with the server's own login."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest

from agents.intake.hosted import reviews, store
from agents.intake.hosted.dashboard import dashboard
from agents.intake.tests.fakes import ANA, BEN, MIA, add_staff
from agents.intake.tests.test_store import count, in_parallel, new_run, result

BAD_DATE = 'Choose a follow-up date from tomorrow to 90 days ahead.'
REVIEW = '# Referral: Maria Garcia, lumbar MRI — NEEDS REVIEW: call the clinic\n\nbody'


def published(owner, event_id: str = 'fax-1', **fields) -> dict:
    """A published NEEDS REVIEW result; again for the same event, a new run of it."""
    job = result(owner, event_id, 'NEEDS REVIEW', REVIEW, **fields)
    store.publish(owner, job)
    return job


def idle(conn, minutes: float = 31) -> None:
    conn.execute('UPDATE intake_public.reviews SET active_at = active_at - make_interval(secs => %s) '
                 'WHERE closed_at IS NULL', (minutes * 60,))


def in_days(days: int) -> date:
    return datetime.now(ZoneInfo('America/New_York')).date() + timedelta(days=days)


def ask_office(conn, job, days: int = 3) -> dict:
    """Ana takes the task and asks the doctor's office."""
    reviews.take(conn, job['id'], ANA, job['started_at'])
    return reviews.decide(conn, job['id'], ANA, job['started_at'], 'ask_office', 'Which knee?', 'right', [],
                          in_days(days))


def come_due(conn) -> None:
    conn.execute('UPDATE intake_public.reviews SET follow_up_on = %s WHERE closed_at IS NULL', (in_days(0),))


def seen(conn):
    """The `taken_at` of the review on screen."""
    return conn.execute('SELECT taken_at FROM intake_public.reviews WHERE closed_at IS NULL').fetchone()[0]


def closed(conn) -> list:
    return [row[0] for row in conn.execute('SELECT closed_why FROM intake_public.reviews ORDER BY id')]


@pytest.fixture
def owner(database, public_database):
    add_staff(database)
    return database


@pytest.fixture
def job(owner):
    return published(owner)


@pytest.fixture
def conn(public_database):
    return public_database


def test_a_task(conn, job):
    [task] = reviews.list_tasks(conn)
    assert task == {
        'id': job['id'], 'event_id': 'fax-1', 'run': job['started_at'], 'title': 'Maria Garcia, lumbar MRI',
        'action': 'call the clinic', 'source': 'fax', 'received_at': job['event']['received_at'],
        'maybe_urgent': False, 'state': 'todo', 'review': None}


def test_only_published_needs_review_results(owner, conn, job):
    store.publish(owner, result(owner, 'fax-ready'))
    run = new_run(conn)
    store.begin_step(conn, run, 'agent')
    store.finish(conn, run, {'outcome': 'NEEDS REVIEW', 'markdown': REVIEW, 'seconds': 1, 'cost_usd': 0})
    assert [task['id'] for task in reviews.list_tasks(conn)] == [job['id']]
    for job_id in (run, uuid4()):
        with pytest.raises(reviews.NotQueued):
            reviews.find_job(conn, job_id)
        with pytest.raises(reviews.NotQueued):
            reviews.take(conn, job_id, ANA, job['started_at'])


def test_maybe_urgent_first_then_oldest(owner, conn):
    for name, text, day in [('new', 'Statistics. Not a stat_code', 23), ('old', 'Routine', 21),
                            ('urgent-new', 'Please do this ASAP.', 24), ('urgent-old', 'Order: STAT', 22)]:
        published(owner, name, text=text, day=day)
    assert [(t['event_id'], t['maybe_urgent']) for t in reviews.list_tasks(conn)] == [
        ('urgent-old', True), ('urgent-new', True), ('old', False), ('new', False)]


def test_the_agents_title_can_be_the_only_urgent_thing(owner, conn):
    """The fax may say it in words the pattern doesn't know, or badly read."""
    titles = {'by-title': '# Referral: Urgent clinical escalation, lumbar MRI — NEEDS REVIEW: call the clinic',
              'by-action': '# Referral: Maria Garcia, lumbar MRI — NEEDS REVIEW: arrange the STAT exam',
              'in-body': '# Referral: Maria Garcia, lumbar MRI — NEEDS REVIEW: call the clinic\n\nNot urgent.',
              'no-title': 'No title'}
    for name, markdown in titles.items():
        store.publish(owner, result(owner, name, 'NEEDS REVIEW', f'\n{markdown}\n\nbody', day=22))
    published(owner, 'old', day=21)
    assert [(t['event_id'], t['maybe_urgent']) for t in reviews.list_tasks(conn)] == [
        ('by-action', True), ('by-title', True), ('old', False), ('in-body', False), ('no-title', False)]
    assert dashboard(conn, {'id': ANA, 'role': 'employee'})['now']['urgent'] == 2


def test_take_decide_reopen(conn, job):
    key = (conn, job['id'])
    task = reviews.take(*key, ANA, job['started_at'])
    assert (task['state'], task['review']['by']) == ('taken', {'id': ANA, 'name': 'Ana'})
    task = reviews.decide(*key, ANA, job['started_at'], 'approved', 'The clinic confirmed.', 'right')
    assert (task['state'], task['review']['decision'], task['review']['note']) == (
        'done', 'approved', 'The clinic confirmed.')
    idle(conn)  # a decision doesn't time out
    shown = seen(conn)
    for change, args in ((reviews.take, ()), (reviews.release, (shown,)),
                         (reviews.decide, ('rejected', 'No.', 'right'))):
        with pytest.raises(reviews.Conflict, match='You have already decided'):
            change(*key, ANA, job['started_at'], *args)
        with pytest.raises(reviews.Conflict, match='Ana has already decided'):
            change(*key, BEN, job['started_at'], *args)
    with pytest.raises(reviews.Conflict, match='Ana'):
        reviews.reopen(*key, BEN, job['started_at'], shown)
    task = reviews.reopen(*key, ANA, job['started_at'], shown)
    assert (task['state'], task['review']) == ('todo', None)
    with pytest.raises(reviews.Conflict, match='already back in To do'):
        reviews.reopen(*key, ANA, job['started_at'], shown)
    reviews.take(*key, BEN, job['started_at'])
    _, _, [first] = reviews.open_task(*key, BEN)
    assert (first['by']['name'], first['decision'], first['closed_why']) == ('Ana', 'approved', 'reopened')


# Waiting for the doctor's office

def test_a_question_waits_until_its_date(conn, job):
    task = ask_office(conn, job)
    assert (task['state'], task['review']['decision'], task['review']['follow_up_on']) == (
        'waiting', 'ask_office', in_days(3))
    idle(conn)  # neither times out
    assert reviews.list_tasks(conn) == [task]
    come_due(conn)
    [due] = reviews.list_tasks(conn)
    assert due == task | {'state': 'todo', 'review': task['review'] | {'follow_up_on': in_days(0)}}
    conn.execute('UPDATE intake_public.reviews SET follow_up_on = %s', (in_days(-5),))
    assert reviews.list_tasks(conn)[0]['state'] == 'todo'


def test_a_day_ends_at_midnight_in_new_york(conn):
    for now, day in (('2026-12-26 04:59Z', 25), ('2026-12-26 05:00Z', 26)):
        today = reviews.TODAY.replace('now()', f"timestamptz '{now}'")
        assert conn.execute(f'SELECT {today}').fetchone() == (date(2026, 12, day),)


def test_due_after_maybe_urgent_and_before_the_rest(owner, conn):
    for name, text, day in [('old', 'Routine', 21), ('due', 'Routine', 23), ('urgent', 'STAT', 25),
                            ('urgent-due', 'STAT', 26), ('waiting', 'Routine', 22)]:
        job = published(owner, name, text=text, day=day)
        if 'due' in name:
            ask_office(conn, job)
            come_due(conn)
        elif name == 'waiting':
            ask_office(conn, job)
    assert [t['event_id'] for t in reviews.list_tasks(conn)] == ['urgent-due', 'urgent', 'due', 'old', 'waiting']


@pytest.mark.parametrize('due', [False, True])
@pytest.mark.parametrize('person', [ANA, BEN])
def test_anyone_can_take_a_waiting_or_due_one(conn, job, person, due):
    ask_office(conn, job)
    if due:
        come_due(conn)
    seen = reviews.list_tasks(conn)[0]['review']['taken_at']
    task = reviews.take(conn, job['id'], person, job['started_at'], seen)
    assert (task['state'], task['review']['by']['id'], task['review']['decision']) == ('taken', person, None)
    assert closed(conn) == ['followed_up', None]
    _, _, [asked] = reviews.open_task(conn, job['id'], person)
    assert (asked['by']['name'], asked['note'], asked['follow_up_on'], asked['closed_why']) == (
        'Ana', 'Which knee?', in_days(0 if due else 3), 'followed_up')


@pytest.mark.parametrize('leave', ['release', 'time out'])
def test_a_waiting_one_that_is_taken_and_left_is_to_do(conn, job, leave):
    asked = ask_office(conn, job)['review']['taken_at']
    reviews.take(conn, job['id'], BEN, job['started_at'], asked)
    if leave == 'release':
        reviews.release(conn, job['id'], BEN, job['started_at'], seen(conn))
    else:
        idle(conn)
    [task] = reviews.list_tasks(conn)
    assert (task['state'], task['review']) == ('todo', None)


def test_a_take_from_an_old_list_does_not_end_a_question(conn, job):
    first = ask_office(conn, job)['review']['taken_at']
    with pytest.raises(reviews.Conflict, match="Ana has asked the doctor's office"):
        reviews.take(conn, job['id'], BEN, job['started_at'])  # saw it before anyone took it
    with pytest.raises(reviews.Conflict, match="You have asked the doctor's office"):
        reviews.take(conn, job['id'], ANA, job['started_at'])
    assert closed(conn) == [None]
    reviews.take(conn, job['id'], ANA, job['started_at'], first)
    reviews.decide(conn, job['id'], ANA, job['started_at'], 'ask_office', 'Still which knee?', 'right', [], in_days(9))
    with pytest.raises(reviews.Conflict, match='Ana has asked'):
        reviews.take(conn, job['id'], BEN, job['started_at'], first)  # saw the first question
    assert closed(conn) == ['followed_up', None]


def test_one_of_two_parallel_takes_of_a_waiting_one_wins(conn, job):
    seen = ask_office(conn, job)['review']['taken_at']
    people = [ANA, BEN]

    def take(conn):
        try:
            return reviews.take(conn, job['id'], people.pop(), job['started_at'], seen)
        except reviews.Conflict as e:
            return str(e)

    results = in_parallel(2, take)
    [won] = [r for r in results if isinstance(r, dict)]
    assert f'{won["review"]["by"]["name"]} has taken this.' in results
    assert closed(conn) == ['followed_up', None]


@pytest.mark.parametrize('person', [ANA, MIA])
@pytest.mark.parametrize('due', [False, True])
def test_a_waiting_or_due_one_is_reopened_by_who_asked_or_a_manager(conn, job, due, person):
    ask_office(conn, job)
    if due:
        come_due(conn)
    with pytest.raises(reviews.Conflict, match='only they or a manager can reopen'):
        reviews.reopen(conn, job['id'], BEN, job['started_at'], seen(conn))
    task = reviews.reopen(conn, job['id'], person, job['started_at'], seen(conn), person == MIA)
    assert (task['state'], task['review'], closed(conn)) == ('todo', None, ['reopened'])


def test_a_new_run_closes_a_waiting_one(owner, conn, job):
    ask_office(conn, job)
    again = published(owner)
    [task] = reviews.list_tasks(conn)
    assert (task['state'], task['review']) == ('todo', None)
    reviews.take(conn, job['id'], BEN, again['started_at'])
    assert closed(conn) == ['rerun', None]


@pytest.mark.parametrize(('decision', 'days', 'message'), [
    ('ask_office', None, BAD_DATE), ('ask_office', -1, BAD_DATE), ('ask_office', 0, BAD_DATE),
    ('ask_office', 1, None), ('ask_office', 90, None), ('ask_office', 91, BAD_DATE),
    ('approved', 3, 'Only a question'), ('rejected', 3, 'Only a question')])
def test_the_follow_up_date(conn, job, decision, days, message):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    day = None if days is None else in_days(days)
    args = (conn, job['id'], ANA, job['started_at'], decision, 'Which knee?', 'right', [], day)
    if message is None:
        assert reviews.decide(*args)['review']['follow_up_on'] == day
        return
    with pytest.raises(reviews.BrokenRule, match=message):
        reviews.decide(*args)
    assert reviews.list_tasks(conn)[0]['state'] == 'taken'


# Was the agent right?

@pytest.mark.parametrize(('agent', 'wrong', 'stored'), [
    ('right', [], []), ('unsure', [], []), ('wrong', ['other'], ['other']),
    ('wrong', ['other', 'exam', 'patient', 'exam'], ['patient', 'exam', 'other']),
    ('wrong', [], None), ('right', ['exam'], None), ('unsure', ['exam'], None)])
def test_what_was_wrong_is_said_only_if_the_agent_was(conn, job, agent, wrong, stored):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    args = (conn, job['id'], ANA, job['started_at'], 'approved', 'Settled.', agent, wrong)
    if stored is None:
        with pytest.raises(reviews.BrokenRule, match='wrong'):
            reviews.decide(*args)
        assert reviews.list_tasks(conn)[0]['state'] == 'taken'
    else:
        review = reviews.decide(*args)['review']
        assert (review['agent'], review['agent_wrong']) == (agent, stored)


# Holding a task

def test_release(conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    shown = seen(conn)
    with pytest.raises(reviews.Conflict, match='Ana has taken'):
        reviews.release(conn, job['id'], BEN, job['started_at'], shown)
    assert reviews.release(conn, job['id'], ANA, job['started_at'], shown)['state'] == 'todo'
    with pytest.raises(reviews.Conflict, match='already back in To do'):
        reviews.release(conn, job['id'], ANA, job['started_at'], shown)
    assert closed(conn) == ['released']


def test_a_manager_releases_what_someone_else_holds(conn, job):
    key = (conn, job['id'], MIA, job['started_at'])
    reviews.take(conn, job['id'], ANA, job['started_at'])
    with pytest.raises(reviews.Conflict, match='Ana has taken this'):
        reviews.reopen(*key, seen(conn), True)
    assert reviews.release(*key, seen(conn), True)['state'] == 'todo'
    with pytest.raises(reviews.Conflict, match="don't hold"):
        reviews.decide(conn, job['id'], ANA, job['started_at'], 'approved', 'Late.', 'right')
    reviews.take(conn, job['id'], ANA, job['started_at'])
    idle(conn)  # the manager's list was a minute old
    assert reviews.release(*key, seen(conn), True)['state'] == 'todo'
    reviews.take(conn, job['id'], ANA, job['started_at'])
    reviews.decide(conn, job['id'], ANA, job['started_at'], 'approved', 'Settled.', 'right')
    with pytest.raises(reviews.Conflict, match='Ana has already decided'):
        reviews.release(*key, seen(conn), True)
    _, _, history = reviews.open_task(conn, job['id'], MIA)
    assert [(r['closed_why'], r['closed_by']) for r in history] == [('released', {'id': MIA, 'name': 'Mia'})] * 2


@pytest.mark.parametrize('change', [reviews.release, reviews.reopen])
@pytest.mark.parametrize('then', ['taken', 'timed out', 'decided', 'idle', 'nobody'])
def test_a_manager_changes_only_what_she_saw(conn, job, change, then):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    if change is reviews.reopen:
        reviews.decide(conn, job['id'], ANA, job['started_at'], 'approved', 'Settled.', 'right')
    old = seen(conn)
    if then == 'timed out' and change is reviews.release:
        idle(conn)  # and Ben takes it over
    else:
        change(conn, job['id'], ANA, job['started_at'], old)
    if then != 'nobody':
        reviews.take(conn, job['id'], BEN, job['started_at'])
    if then == 'decided':
        reviews.decide(conn, job['id'], BEN, job['started_at'], 'rejected', 'No.', 'right')
    if then == 'idle':
        idle(conn)
    before = conn.execute('SELECT * FROM intake_public.reviews ORDER BY id').fetchall()
    message = {'decided': 'Ben has already decided this', 'idle': 'already back in To do',
               'nobody': 'already back in To do'}.get(then, 'Ben has taken this')
    with pytest.raises(reviews.Conflict, match=message):
        change(conn, job['id'], MIA, job['started_at'], old, True)
    assert conn.execute('SELECT * FROM intake_public.reviews ORDER BY id').fetchall() == before


def test_an_old_page_of_your_own_changes_nothing(conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    old = seen(conn)
    reviews.release(conn, job['id'], ANA, job['started_at'], old)
    reviews.take(conn, job['id'], ANA, job['started_at'])
    with pytest.raises(reviews.Conflict, match='You have taken this'):
        reviews.release(conn, job['id'], ANA, job['started_at'], old)
    assert closed(conn) == ['released', None]


def test_nobody_is_named_when_a_hold_ends_by_itself(owner, conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    idle(conn)
    reviews.take(conn, job['id'], BEN, job['started_at'])
    published(owner)
    _, _, history = reviews.open_task(conn, job['id'], ANA)
    assert [(r['closed_why'], r['closed_by']) for r in history] == [('rerun', None), ('timed_out', None)]


def test_one_of_many_parallel_takes_wins(owner, conn, job):
    people = [uuid4() for _ in range(10)]
    for n, person in enumerate(people):
        owner.execute('INSERT INTO intake_public.staff (user_id, name) VALUES (%s, %s)', (person, f'P{n}'))
    waiting = list(people)

    def take(conn):
        try:
            return reviews.take(conn, job['id'], waiting.pop(), job['started_at'])
        except reviews.Conflict as e:
            return str(e)

    results = in_parallel(10, take)
    [won] = [r for r in results if isinstance(r, dict)]
    assert {r for r in results if isinstance(r, str)} == {f'{won["review"]["by"]["name"]} has taken this.'}
    assert count(conn, 'reviews') == 1


def test_the_index_alone_refuses_a_second_open_review(conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute('INSERT INTO intake_public.reviews (job_id, run_started_at, user_id) VALUES (%s, %s, %s)',
                     (job['id'], job['started_at'], BEN))


def test_taking_what_you_hold_keeps_the_same_review(conn, job):
    first = reviews.take(conn, job['id'], ANA, job['started_at'])
    idle(conn)
    assert reviews.take(conn, job['id'], ANA, job['started_at']) == first
    assert count(conn, 'reviews') == 1


def test_a_claim_times_out_when_someone_else_takes_it(conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    shown = seen(conn)
    idle(conn, 29)
    with pytest.raises(reviews.Conflict, match='Ana has taken'):
        reviews.take(conn, job['id'], BEN, job['started_at'])
    idle(conn, 2)
    [task] = reviews.list_tasks(conn)
    assert (task['state'], task['review']) == ('todo', None)
    assert reviews.take(conn, job['id'], BEN, job['started_at'])['review']['by']['name'] == 'Ben'
    assert closed(conn) == ['timed_out', None]
    for change, args in ((reviews.decide, ('approved', 'Late.', 'right')), (reviews.release, (shown,))):
        with pytest.raises(reviews.Conflict, match='Ben has taken'):
            change(conn, job['id'], ANA, job['started_at'], *args)


def test_an_idle_claim_that_nobody_took_still_counts(conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    idle(conn)
    task = reviews.decide(conn, job['id'], ANA, job['started_at'], 'rejected', 'A duplicate.', 'unsure')
    assert task['state'] == 'done'


def test_opening_a_task_is_activity_only_by_its_holder(conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    idle(conn)
    task, _, history = reviews.open_task(conn, job['id'], BEN)
    assert (task['state'], history) == ('todo', [])
    task, shown, _ = reviews.open_task(conn, job['id'], ANA)
    assert (task['state'], shown['output_md']) == ('taken', REVIEW)


def test_a_new_run_starts_again_and_keeps_the_history(owner, conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    reviews.decide(conn, job['id'], ANA, job['started_at'], 'approved', 'Settled.', 'right')
    shown = seen(conn)
    again = published(owner)
    assert (again['id'], again['started_at'] > job['started_at']) == (job['id'], True)
    [task] = reviews.list_tasks(conn)
    assert (task['state'], task['review'], task['run']) == ('todo', None, again['started_at'])
    for change, args in ((reviews.take, ()), (reviews.release, (shown,)), (reviews.reopen, (shown,)),
                         (reviews.decide, ('approved', 'Old.', 'right'))):
        with pytest.raises(reviews.Conflict, match='run again'):
            change(conn, job['id'], ANA, job['started_at'], *args)
    _, _, [old] = reviews.open_task(conn, job['id'], BEN)
    assert (old['decision'], old['closed_why']) == ('approved', 'rerun')
    reviews.take(conn, job['id'], BEN, again['started_at'])
    assert closed(conn) == ['rerun', None]


def test_a_decision_waits_for_a_new_run_being_published(owner, conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    with ThreadPoolExecutor(1) as pool:
        with owner.transaction():
            published(owner)
            late = pool.submit(reviews.decide, conn, job['id'], ANA, job['started_at'], 'approved', 'Settled.', 'right')
            with pytest.raises(TimeoutError):
                late.result(0.5)
        with pytest.raises(reviews.Conflict, match='run again'):
            late.result()


def test_a_run_is_compared_as_a_time(conn, job):
    run = job['started_at'].astimezone(UTC)
    elsewhere = datetime.fromisoformat((run + timedelta(hours=5)).isoformat().replace('+00:00', '+05:00'))
    assert elsewhere.isoformat() != run.isoformat()
    assert reviews.take(conn, job['id'], ANA, elsewhere)['state'] == 'taken'
    with pytest.raises(reviews.Conflict, match='run again'):
        reviews.take(conn, job['id'], ANA, run + timedelta(microseconds=1))


def test_reviews_survive_a_new_id_and_the_daily_deletion(owner, conn, job):
    reviews.take(conn, job['id'], ANA, job['started_at'])
    moved = job | {'id': uuid4()}  # the source table was rebuilt
    store.publish(owner, moved)
    conn.execute("UPDATE intake_public.jobs SET created_at = now() - interval '90 days'")
    old = new_run(conn)
    conn.execute("UPDATE intake_public.jobs SET created_at = now() - interval '90 days' WHERE id = %s", (old,))
    store.delete_old(conn)
    assert count(conn, 'jobs') == 1
    assert reviews.open_task(conn, moved['id'], ANA)[0]['state'] == 'taken'
    with pytest.raises(psycopg.errors.IntegrityError):  # not even the owner, by accident
        owner.execute('DELETE FROM intake_public.jobs')


DECIDED = {'decision': "'approved'", 'note': "'x'", 'decided_at': 'now()', 'agent': "'right'", 'agent_wrong': "'{}'"}
ASKED = DECIDED | {'decision': "'ask_office'", 'follow_up_on': 'current_date'}
WRONG = DECIDED | {'agent': "'wrong'", 'agent_wrong': "'{exam,other}'"}


def store_review(conn, job, columns: dict) -> None:
    reviews.take(conn, job['id'], ANA, job['started_at'])
    conn.execute(f'UPDATE intake_public.reviews SET {", ".join(f"{c} = {value}" for c, value in columns.items())}')


@pytest.mark.parametrize('columns', [DECIDED, ASKED, WRONG, DECIDED | {'agent': "'unsure'"}])
def test_the_table_takes_a_whole_decision(conn, job, columns):
    store_review(conn, job, columns)


@pytest.mark.parametrize('columns', [
    *({c: value for c, value in DECIDED.items() if c != left_out} for left_out in DECIDED),
    DECIDED | {'note': "''"}, DECIDED | {'decision': "'maybe'"}, DECIDED | {'agent': "'maybe'"},
    ASKED | {'follow_up_on': 'NULL'}, DECIDED | {'follow_up_on': 'current_date'}, {'follow_up_on': 'current_date'},
    WRONG | {'agent_wrong': "'{}'"}, WRONG | {'agent_wrong': "'{exam,weather}'"}, WRONG | {'agent_wrong': "'{NULL}'"},
    DECIDED | {'agent_wrong': "'{exam}'"}, DECIDED | {'agent': "'unsure'", 'agent_wrong': "'{exam}'"},
    {'closed_at': 'now()'}, {'closed_why': "'released'"}, {'closed_by': 'user_id'}])
def test_the_table_refuses_half_a_decision(conn, job, columns):
    with pytest.raises(psycopg.errors.CheckViolation):
        store_review(conn, job, columns)
