"""The work queue: the published results a person must decide on, who holds each, and what they decided. Every change
is one transaction that first locks the job's row, so two people can't both act on what they saw. Nothing here writes
to `jobs` or deletes a review."""

from collections.abc import Collection
from datetime import date, datetime, timedelta
from typing import Literal, get_args
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from agents.intake.citations import split_title
from agents.intake.hosted import store

Decision = Literal['approved', 'ask_office', 'rejected']
Verdict = Literal['right', 'wrong', 'unsure']  # was the agent right?
Wrong = Literal['patient', 'exam', 'insurance', 'documents', 'urgency', 'not_needed', 'other']
IDLE = timedelta(minutes=30)  # after this without activity anyone may take the task
URGENT = r'\y(stat|urgent|urgently|emergency|emergent|asap)\y'  # \y is Postgres's word boundary
TITLE = r"substring(j.output_md FROM '(?n)^# .*')"  # the line that `split_title` reads: the title and the action
TODAY = "(now() AT TIME ZONE 'America/New_York')::date"  # the clinic's calendar
MAX_FOLLOW_UP = 90  # days ahead
BAD_DATE = f'Choose a follow-up date from tomorrow to {MAX_FOLLOW_UP} days ahead.'
NO_DATE = "Only a question to the doctor's office has a follow-up date."
BAD_WRONG = 'Say what the agent got wrong, and only if it was wrong.'

QUEUED = "j.visitor IS NULL AND j.decision = 'needs_review' AND j.started_at IS NOT NULL"
REVIEW = ('r.user_id, s.name, r.taken_at, r.decision, r.note, r.follow_up_on, r.agent, r.agent_wrong, r.decided_at, '
          'r.closed_at, r.closed_why, r.closed_by, '
          '(SELECT c.name FROM intake_public.staff c WHERE c.user_id = r.closed_by) AS closer')
# With the review that is decided or still held. An idle one is left out: the task is free again.
TASKS = f"""
    SELECT j.id, j.event_id, j.started_at, j.output_md, j.event->>'source' AS source,
      j.event->>'received_at' AS received_at, {REVIEW},
      EXISTS (SELECT FROM jsonb_array_elements(j.event->'pages') page WHERE page->>'text' ~* %(urgent)s)
        OR coalesce({TITLE} ~* %(urgent)s, false) AS maybe_urgent,
      coalesce(r.follow_up_on <= {TODAY}, false) AS due
    FROM intake_public.jobs j
      LEFT JOIN intake_public.reviews r ON r.job_id = j.id AND r.run_started_at = j.started_at AND r.closed_at IS NULL
        AND (r.decided_at IS NOT NULL OR r.active_at >= now() - %(idle)s)
      LEFT JOIN intake_public.staff s ON s.user_id = r.user_id
    WHERE {QUEUED} AND (%(job_id)s::uuid IS NULL OR j.id = %(job_id)s)
    ORDER BY maybe_urgent DESC, due DESC, (j.event->>'received_at')::timestamptz, j.event_id"""


class NotQueued(Exception):
    """There is no such task."""


class Conflict(Exception):
    """The task isn't as the caller saw it. The message is safe to show, and names who holds or decided it."""


class BrokenRule(Exception):
    """The answers don't go together, or the date is out of range. The message is safe to show."""


def _review(row: dict) -> dict:
    closer = {'id': row['closed_by'], 'name': row['closer']} if row['closed_by'] else None
    return {'by': {'id': row['user_id'], 'name': row['name']}, 'closed_by': closer} | {
        name: row[name] for name in ('taken_at', 'decision', 'note', 'follow_up_on', 'agent', 'agent_wrong',
                                     'decided_at', 'closed_at', 'closed_why')}


def _state(row: dict) -> str:
    if row['user_id'] is None or row['due']:
        return 'todo'
    if row['follow_up_on']:
        return 'waiting'
    return 'done' if row['decided_at'] else 'taken'


def _task(row: dict) -> dict:
    """A task to do has a review only if a question to the doctor's office is due."""
    title, action, _ = split_title(row['output_md'] or '')
    return {'id': row['id'], 'event_id': row['event_id'], 'run': row['started_at'], 'title': title, 'action': action,
            'source': row['source'], 'received_at': row['received_at'], 'maybe_urgent': row['maybe_urgent'],
            'state': _state(row), 'review': None if row['user_id'] is None else _review(row)}


def list_tasks(conn: psycopg.Connection, job_id: UUID | None = None) -> list[dict]:
    """Every task, or only this one: maybe urgent first, then due follow-ups, then the oldest."""
    rows = conn.cursor(row_factory=dict_row).execute(TASKS, {'urgent': URGENT, 'idle': IDLE, 'job_id': job_id})
    return [_task(row) for row in rows]


def find_job(conn: psycopg.Connection, job_id: UUID) -> dict:
    """The row behind a task. It holds a file path, so never return it as it is."""
    if not conn.execute(f'SELECT 1 FROM intake_public.jobs j WHERE j.id = %s AND {QUEUED}', (job_id,)).fetchone():
        raise NotQueued
    return store.get_run(conn, job_id)


def _lock(conn: psycopg.Connection, job_id: UUID, run: datetime | None = None) -> None:
    """Hold the job's row until the transaction ends, and close a review of an earlier run. `run` is the one the caller
    saw: Postgres compares it as a time, whatever its offset."""
    row = conn.execute(f"""SELECT %s::timestamptz IS DISTINCT FROM j.started_at FROM intake_public.jobs j
        WHERE j.id = %s AND {QUEUED} FOR UPDATE""", (run, job_id)).fetchone()
    if row is None:
        raise NotQueued
    if run is not None and row[0]:
        raise Conflict('This referral was run again. Look at the new summary first.')
    conn.execute("""UPDATE intake_public.reviews r SET closed_at = now(), closed_why = 'rerun'
        FROM intake_public.jobs j WHERE j.id = r.job_id AND r.job_id = %s AND r.closed_at IS NULL
          AND r.run_started_at <> j.started_at""", (job_id,))


def _open_review(conn: psycopg.Connection, job_id: UUID) -> dict | None:
    """The review that is held or decided, idle or not. Call it after `_lock`."""
    return conn.cursor(row_factory=dict_row).execute("""
        SELECT r.id, r.user_id, s.name, r.taken_at, r.decision, r.decided_at,
          r.decided_at IS NULL AND r.active_at < now() - %s AS idle
        FROM intake_public.reviews r JOIN intake_public.staff s ON s.user_id = r.user_id
        WHERE r.job_id = %s AND r.closed_at IS NULL""", (IDLE, job_id)).fetchone()


def _who(review: dict, user_id: UUID) -> str:
    return 'You have' if review['user_id'] == user_id else f'{review["name"]} has'


def _refusal(review: dict, user_id: UUID) -> Conflict:
    """Why the caller can't act on a review that is decided, or held by someone else."""
    if review['decided_at']:
        return Conflict(f'{_who(review, user_id)} already decided this.')
    return Conflict(f'{_who(review, user_id)} taken this.')


def _as_seen(conn: psycopg.Connection, job_id: UUID, user_id: UUID, seen: datetime) -> dict:
    """The open review, if it is the one the caller saw. `seen` is its `taken_at`, so that an old page can't end a hold
    or a decision that came later."""
    review = _open_review(conn, job_id)
    if review and review['taken_at'] == seen:
        return review
    if review is None or review['idle']:
        raise Conflict('This is already back in To do.')
    raise _refusal(review, user_id)


def _held(conn: psycopg.Connection, job_id: UUID, user_id: UUID) -> int:
    """The id of the review the caller holds. Idle is fine as long as nobody else took the task."""
    review = _open_review(conn, job_id)
    if review and not review['decided_at'] and review['user_id'] == user_id:
        return review['id']
    if review is None or review['idle']:
        raise Conflict("You don't hold this any more. Take it first.")
    raise _refusal(review, user_id)


def _close(conn: psycopg.Connection, review_id: int, why: str, by: UUID | None = None) -> None:
    conn.execute('UPDATE intake_public.reviews SET closed_at = now(), closed_why = %s, closed_by = %s WHERE id = %s',
                 (why, by, review_id))


def open_task(conn: psycopg.Connection, job_id: UUID, user_id: UUID) -> tuple[dict, dict, list[dict]]:
    """The task, its job's row, and its closed reviews, newest first. Counts as activity if the caller holds it."""
    with conn.transaction():
        _lock(conn, job_id)
        conn.execute("""UPDATE intake_public.reviews SET active_at = now()
            WHERE job_id = %s AND user_id = %s AND closed_at IS NULL AND decided_at IS NULL""", (job_id, user_id))
        history = conn.cursor(row_factory=dict_row).execute(f"""SELECT {REVIEW} FROM intake_public.reviews r
            JOIN intake_public.staff s ON s.user_id = r.user_id
            WHERE r.job_id = %s AND r.closed_at IS NOT NULL ORDER BY r.id DESC""", (job_id,)).fetchall()
        return list_tasks(conn, job_id)[0], store.get_run(conn, job_id), [_review(row) for row in history]


def take(conn: psycopg.Connection, job_id: UUID, user_id: UUID, run: datetime, asked: datetime | None = None) -> dict:
    """Hold the task. Taking what you already hold only counts as activity. Anyone may take a question to the doctor's
    office, before its date too: the office may answer early, and whoever asked may be away. `asked` is the `taken_at` of
    the question the caller saw, so that an old list can't end one they haven't read."""
    with conn.transaction():
        _lock(conn, job_id, run)
        review = _open_review(conn, job_id)
        if review and not review['decided_at'] and review['user_id'] == user_id:
            conn.execute('UPDATE intake_public.reviews SET active_at = now() WHERE id = %s', (review['id'],))
        elif review and not review['idle'] and review['decision'] != 'ask_office':
            raise _refusal(review, user_id)
        elif review and review['decided_at'] and review['taken_at'] != asked:
            raise Conflict(f"{_who(review, user_id)} asked the doctor's office. Look at the question first.")
        else:
            if review:
                _close(conn, review['id'], 'followed_up' if review['decided_at'] else 'timed_out')
            conn.execute("""INSERT INTO intake_public.reviews (job_id, run_started_at, user_id)
                SELECT id, started_at, %s FROM intake_public.jobs WHERE id = %s""", (user_id, job_id))
        return list_tasks(conn, job_id)[0]


def release(conn: psycopg.Connection, job_id: UUID, user_id: UUID, run: datetime, seen: datetime,
            manager: bool = False) -> dict:
    """Back to To do. A manager can release what someone else holds; the history says who did."""
    with conn.transaction():
        _lock(conn, job_id, run)
        review = _as_seen(conn, job_id, user_id, seen)
        if review['decided_at'] or review['user_id'] != user_id and not manager:
            raise _refusal(review, user_id)
        _close(conn, review['id'], 'released', user_id)
        return list_tasks(conn, job_id)[0]


def _check(conn: psycopg.Connection, decision: Decision, agent: Verdict, agent_wrong: Collection[Wrong],
           follow_up_on: date | None) -> None:
    """The table refuses most of this too, but can't say why."""
    if decision == 'ask_office':
        in_range = conn.execute(f'SELECT %s::date BETWEEN {TODAY} + 1 AND {TODAY} + %s::int',
                                (follow_up_on, MAX_FOLLOW_UP)).fetchone()[0]
        if not in_range:  # None without a date
            raise BrokenRule(BAD_DATE)
    elif follow_up_on:
        raise BrokenRule(NO_DATE)
    if (agent == 'wrong') != bool(agent_wrong):
        raise BrokenRule(BAD_WRONG)


def decide(conn: psycopg.Connection, job_id: UUID, user_id: UUID, run: datetime, decision: Decision, note: str,
           agent: Verdict, agent_wrong: Collection[Wrong] = (), follow_up_on: date | None = None) -> dict:
    with conn.transaction():
        _lock(conn, job_id, run)
        review_id = _held(conn, job_id, user_id)
        _check(conn, decision, agent, agent_wrong, follow_up_on)
        wrong = [name for name in get_args(Wrong) if name in agent_wrong]  # each once, always in this order
        conn.execute("""UPDATE intake_public.reviews SET decision = %s, note = %s, agent = %s, agent_wrong = %s,
            follow_up_on = %s, decided_at = now(), active_at = now() WHERE id = %s""",
                     (decision, note, agent, wrong, follow_up_on, review_id))
        return list_tasks(conn, job_id)[0]


def reopen(conn: psycopg.Connection, job_id: UUID, user_id: UUID, run: datetime, seen: datetime,
           manager: bool = False) -> dict:
    """Back to To do, by the person who decided or a manager. The history keeps it, with who reopened it."""
    with conn.transaction():
        _lock(conn, job_id, run)
        review = _as_seen(conn, job_id, user_id, seen)
        if not review['decided_at']:
            raise _refusal(review, user_id)
        if review['user_id'] != user_id and not manager:
            raise Conflict(f'{review["name"]} decided this, so only they or a manager can reopen it.')
        _close(conn, review['id'], 'reopened', user_id)
        return list_tasks(conn, job_id)[0]
