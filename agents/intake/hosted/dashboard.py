"""The dashboard's numbers. What needs someone now comes from the work queue's own list, so the two always agree."""

from collections import Counter
from datetime import timedelta

import psycopg
from psycopg.rows import dict_row

from agents.intake.hosted import reviews

WEEK = timedelta(hours=7 * 24)  # hours, because a week in days would change length with the clocks
ENOUGH = 5  # decisions. The middle one of fewer says little.


def _now(conn: psycopg.Connection, tasks: list[dict], held: Counter, me: dict) -> dict:
    todo = [task for task in tasks if task['state'] == 'todo']
    oldest = conn.execute('SELECT min(completed_at) FROM intake_public.jobs WHERE id = ANY(%s)',
                          ([task['id'] for task in todo],)).fetchone()[0]
    return {'todo': len(todo), 'urgent': sum(task['maybe_urgent'] for task in todo),
            'due': sum(task['review'] is not None for task in todo),  # only a due question still has its review
            'mine': held[me['id']], 'taken': held.total() - held[me['id']],
            'waiting': sum(task['state'] == 'waiting' for task in tasks), 'oldest': oldest}


def _week(conn: psycopg.Connection) -> dict:
    counts = conn.cursor(row_factory=dict_row).execute("""
        SELECT count(*) AS referrals, count(*) FILTER (WHERE decision = 'ready') AS ready,
          count(*) FILTER (WHERE decision = 'needs_review') AS needs_review,
          count(*) FILTER (WHERE decision = 'missing_docs') AS missing_docs
        FROM intake_public.jobs
        WHERE visitor IS NULL AND status = 'completed' AND completed_at >= now() - %s""", (WEEK,)).fetchone()
    # A decision about an earlier run is left out: completed_at is the current run's.
    decided, median = conn.execute("""
        SELECT count(*),
          round(percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM decided_at - completed_at)))
        FROM (SELECT j.completed_at, min(r.decided_at) AS decided_at
              FROM intake_public.jobs j
                JOIN intake_public.reviews r ON r.job_id = j.id AND r.run_started_at = j.started_at
              WHERE j.visitor IS NULL GROUP BY j.id) first
        WHERE decided_at >= now() - %s""", (WEEK,)).fetchone()
    return counts | {'decided': decided, 'median_seconds': int(median) if decided >= ENOUGH else None}


def _team(conn: psycopg.Connection, held: Counter) -> dict:
    """The agent's score is of every decision ever made: a referral decided twice counts twice."""
    agent = dict(conn.execute("""SELECT agent, count(*) FROM intake_public.reviews
        WHERE decided_at IS NOT NULL GROUP BY agent""").fetchall())
    mistakes = conn.cursor(row_factory=dict_row).execute("""SELECT unnest(agent_wrong) AS what, count(*) AS count
        FROM intake_public.reviews GROUP BY what ORDER BY count DESC, what""").fetchall()
    people = conn.cursor(row_factory=dict_row).execute("""
        SELECT s.user_id AS id, s.name, count(r.id) AS decided
        FROM intake_public.staff s
          LEFT JOIN intake_public.reviews r ON r.user_id = s.user_id AND r.decided_at >= now() - %s
        WHERE s.active GROUP BY s.user_id ORDER BY s.name, s.user_id""", (WEEK,)).fetchall()
    return {'agent': {verdict: agent.get(verdict, 0) for verdict in ('right', 'wrong', 'unsure')} | {
                'mistakes': mistakes},
            'people': [person | {'taken': held[person['id']]} for person in people]}


def dashboard(conn: psycopg.Connection, me: dict) -> dict:
    """`me` is what `Staff` gave. The team's part is only for a manager."""
    tasks = reviews.list_tasks(conn)
    held = Counter(task['review']['by']['id'] for task in tasks if task['state'] == 'taken')
    return {'me': me, 'now': _now(conn, tasks, held, me), 'week': _week(conn),
            'team': _team(conn, held) if me['role'] == 'manager' else None}
