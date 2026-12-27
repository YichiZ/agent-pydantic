"""The dashboard's numbers, against a small set of referrals counted by hand."""

from datetime import datetime, timedelta

import pytest

from agents.intake.hosted import reviews, store
from agents.intake.hosted.dashboard import dashboard
from agents.intake.tests.fakes import ANA, BEN, MIA, add_staff
from agents.intake.tests.test_reviews import in_days, published
from agents.intake.tests.test_store import new_run, result

EMPLOYEE, MANAGER = ({'id': ANA, 'name': 'Ana', 'role': 'employee'}, {'id': MIA, 'name': 'Mia', 'role': 'manager'})
DAY = 24  # hours


@pytest.fixture
def owner(database, public_database):
    add_staff(database)
    return database


@pytest.fixture
def conn(public_database):
    return public_database


def finished(owner, hours_ago: float, name: str, outcome: str = 'NEEDS REVIEW', **fields) -> dict:
    """A published referral whose run ended that long ago."""
    job = (published(owner, name, **fields) if outcome == 'NEEDS REVIEW' else result(owner, name, outcome, **fields))
    job['completed_at'] -= timedelta(hours=hours_ago)
    store.publish(owner, job)
    return job


def take(conn, job: dict, who) -> None:
    reviews.take(conn, job['id'], who, job['started_at'])


def taken_at(conn, job: dict):
    return reviews.list_tasks(conn, job['id'])[0]['review']['taken_at']


def decide(conn, job: dict, who, after: float, agent: str = 'right', wrong=(), decision: str = 'approved',
           due: int | None = None) -> None:
    """Taken and decided, `after` hours after the run ended."""
    take(conn, job, who)
    reviews.decide(conn, job['id'], who, job['started_at'], decision, 'Settled.', agent, wrong,
                   None if due is None else in_days(max(due, 1)))
    conn.execute('UPDATE intake_public.reviews SET decided_at = %s WHERE job_id = %s AND closed_at IS NULL',
                 (job['completed_at'] + timedelta(hours=after), job['id']))
    if due == 0:
        conn.execute('UPDATE intake_public.reviews SET follow_up_on = %s WHERE job_id = %s', (in_days(0), job['id']))


@pytest.fixture
def clinic(owner, conn) -> dict:
    """Twelve published referrals. Seven ended in the last 7 days, and people decided on four of those."""
    finished(owner, 1, 'ready', 'READY')
    finished(owner, 8 * DAY, 'ready-old', 'READY')
    finished(owner, 2, 'missing', 'MISSING DOCUMENTS')
    finished(owner, 30, 'urgent', text='Order: STAT')                                          # to do
    oldest = finished(owner, 9 * DAY, 'left')                                                  # to do: Ben left it
    take(conn, oldest, BEN)
    conn.execute("UPDATE intake_public.reviews SET active_at = now() - interval '31 minutes'")
    decide(conn, finished(owner, 50, 'due'), ANA, 1, 'unsure', decision='ask_office', due=0)   # to do
    decide(conn, finished(owner, 50, 'waiting'), BEN, 2, decision='ask_office', due=3)
    decide(conn, finished(owner, 50, 'done'), BEN, 3, 'wrong', ['insurance', 'exam'])
    decide(conn, finished(owner, 10 * DAY, 'done-old'), BEN, 1, 'wrong', ['insurance'])
    take(conn, finished(owner, 10 * DAY, 'taken'), ANA)
    twice = finished(owner, 50, 'twice')                                                       # the first one counts
    decide(conn, twice, ANA, 4)
    reviews.reopen(conn, twice['id'], MIA, twice['started_at'], taken_at(conn, twice), True)
    decide(conn, twice, BEN, 40)
    again = finished(owner, 10 * DAY, 'again')                                                 # to do: it ran again
    decide(conn, again, ANA, 9.5 * DAY)
    finished(owner, 8 * DAY, 'again')
    run = new_run(conn)  # nobody's referral
    conn.execute("UPDATE intake_public.jobs SET status = 'completed', decision = 'ready', completed_at = now() "
                 'WHERE id = %s', (run,))
    return oldest


def test_what_needs_someone_now(conn, clinic):
    now = dashboard(conn, EMPLOYEE)['now']
    assert now == {'todo': 4, 'urgent': 1, 'due': 1, 'mine': 1, 'taken': 0, 'waiting': 1, 'oldest': clinic['completed_at']}
    states = [task['state'] for task in reviews.list_tasks(conn)]
    assert (states.count('todo'), states.count('waiting')) == (now['todo'], now['waiting'])
    ben = dashboard(conn, EMPLOYEE | {'id': BEN})['now']
    assert (ben['mine'], ben['taken']) == (0, 1)  # his hold is idle, Ana's isn't


def test_the_last_seven_days(owner, conn, clinic):
    week = {'referrals': 7, 'ready': 1, 'needs_review': 5, 'missing_docs': 1, 'decided': 4, 'median_seconds': None}
    assert dashboard(conn, EMPLOYEE)['week'] == week
    decide(conn, finished(owner, 100, 'fifth'), ANA, 90)  # 1, 2, 3, 4 and 90 hours
    assert dashboard(conn, EMPLOYEE)['week'] == week | {
        'referrals': 8, 'needs_review': 6, 'decided': 5, 'median_seconds': 3 * 3600}


def test_a_week_is_168_hours_and_failed_runs_are_left_out(owner, conn):
    finished(owner, 167.9, 'in', 'READY')
    finished(owner, 168.1, 'out', 'READY')
    store.publish(owner, finished(owner, 1, 'failed') | {'status': 'failed', 'decision': None})
    late = finished(owner, 200, 'late')  # an old run, decided this week
    decide(conn, late, ANA, 100)
    conn.execute("SET TIME ZONE 'America/New_York'")
    week = dashboard(conn, EMPLOYEE)['week']
    assert (week['referrals'], week['ready'], week['decided']) == (1, 1, 1)


def test_a_decision_from_before_this_week_is_not_this_weeks_when_decided_again(owner, conn):
    job = finished(owner, 10 * DAY, 'fax-1')
    decide(conn, job, ANA, 1)
    reviews.reopen(conn, job['id'], ANA, job['started_at'], taken_at(conn, job))
    decide(conn, job, BEN, 9 * DAY)
    assert dashboard(conn, EMPLOYEE)['week']['decided'] == 0


def test_the_team_is_only_for_a_manager(conn, clinic):
    assert dashboard(conn, EMPLOYEE)['team'] is None
    answer = dashboard(conn, MANAGER)
    assert (answer['me'], answer['now']['mine']) == (MANAGER, 0)
    assert answer['team'] == {  # with the history: "twice" counts twice, and "again" though it ran again
        'agent': {'right': 4, 'wrong': 2, 'unsure': 1,
                  'mistakes': [{'what': 'insurance', 'count': 2}, {'what': 'exam', 'count': 1}]},
        'people': [{'id': ANA, 'name': 'Ana', 'taken': 1, 'decided': 3},  # not Gone, who left
                   {'id': BEN, 'name': 'Ben', 'taken': 0, 'decided': 3},
                   {'id': MIA, 'name': 'Mia', 'taken': 0, 'decided': 0}]}


def test_nothing_yet(owner, conn):
    answer = dashboard(conn, MANAGER)
    assert answer['now'] == {'todo': 0, 'urgent': 0, 'due': 0, 'mine': 0, 'taken': 0, 'waiting': 0, 'oldest': None}
    assert answer['week'] == {'referrals': 0, 'ready': 0, 'needs_review': 0, 'missing_docs': 0, 'decided': 0,
                              'median_seconds': None}
    assert answer['team']['agent'] == {'right': 0, 'wrong': 0, 'unsure': 0, 'mistakes': []}
    assert [(p['taken'], p['decided']) for p in answer['team']['people']] == [(0, 0)] * 3


def test_times_have_a_zone(conn, clinic):
    oldest = dashboard(conn, EMPLOYEE)['now']['oldest']
    assert isinstance(oldest, datetime) and oldest.tzinfo
