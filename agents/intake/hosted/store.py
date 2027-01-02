"""The hosted server's tables, in Postgres schema intake_public: published results, the staff's own runs and chats, what
they have spent, and the work queue (reviews.py). A "visitor" here is the member of staff who started a run or a chat:
a row of `jobs` without one is a published result. Limits are per UTC day."""

import re
from contextlib import suppress
from datetime import UTC, date, datetime, timedelta
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from agents.intake.jobs import DECISIONS
from agents.intake.models import Event

DAILY_USD = 5  # OpenAI, for everyone together
VISITOR_USD = 1.5  # of it, for each visitor: a run and a question at once, and a few that fail
# A reservation is settled by then, or its request failed: an answer takes up to 150 s and the agent step 4 minutes.
IN_PROGRESS = timedelta(minutes=5)
RUNS_PER_DAY = 100  # each visitor
QUESTIONS_PER_DAY = 30  # each visitor
KEEP_DAYS = 30
MAX_FOUND = 100

USED_UP = ("Today's budget for this page is used up. Try again after midnight UTC.",
           "You have used your share of today's budget. Try again after midnight UTC.")
BUSY = ('The page is busy. Try again in a minute.', 'You have too much in progress. Try again in a minute.')

NOT_STARTED = 'The run could not be started. Try again.'

ACTIVE = ('pending', 'in_progress')
# After this long nothing should be working on the run: its task was lost, or its workflow's 12 minutes are over.
LOST = {'pending': (timedelta(minutes=5), 'created_at', 'The run did not start. Try again.'),
        'in_progress': (timedelta(minutes=15), 'started_at', 'The run could not be finished.')}

APP_ROLE = 'intake_public_app'
ALL = 'SELECT, INSERT, UPDATE, DELETE'
# What that login may do with each. It can't add itself to the staff, or delete a review.
TABLES = {'jobs': ALL, 'job_steps': ALL, 'chats': ALL, 'chat_messages': ALL, 'usage': ALL, 'staff': 'SELECT',
          'reviews': 'SELECT, INSERT, UPDATE'}
# NaN sorts above every number in Postgres, so "< 'Infinity'" refuses it too.
SCHEMA = """
CREATE SCHEMA IF NOT EXISTS intake_public;
CREATE TABLE IF NOT EXISTS intake_public.jobs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  event_id text NOT NULL,
  event jsonb,  -- null until the fax is read
  pdf_path text NOT NULL,
  pdf_sha256 text NOT NULL,
  visitor text,  -- the staff id of who started it; null for a published result
  current_step text,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'in_progress', 'completed', 'failed', 'cancelled')),
  decision text CHECK (decision IN ('ready', 'needs_review', 'missing_docs')),
  output_md text,
  error text,
  seconds double precision,
  cost_usd double precision,
  created_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  completed_at timestamptz);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_published_event ON intake_public.jobs (event_id) WHERE visitor IS NULL;
CREATE TABLE IF NOT EXISTS intake_public.job_steps (
  job_id uuid REFERENCES intake_public.jobs ON DELETE CASCADE,
  step text,
  output jsonb,  -- set once, when the step is done
  attempts integer NOT NULL DEFAULT 1,
  started_at timestamptz NOT NULL DEFAULT now(),  -- of the last attempt
  finished_at timestamptz,
  cost_usd double precision,
  PRIMARY KEY (job_id, step));
CREATE TABLE IF NOT EXISTS intake_public.chats (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  visitor text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS intake_public.chat_messages (
  chat_id uuid REFERENCES intake_public.chats ON DELETE CASCADE,
  n integer,
  messages jsonb NOT NULL,  -- what this turn added to the model's history
  answer jsonb NOT NULL,
  cost_usd double precision,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (chat_id, n));
CREATE TABLE IF NOT EXISTS intake_public.usage (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  day date NOT NULL,
  visitor text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('run', 'chat')),
  reserved_usd numeric NOT NULL CHECK (reserved_usd >= 0 AND reserved_usd < 'Infinity'),
  actual_usd numeric CHECK (actual_usd >= 0 AND actual_usd < 'Infinity'),
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS intake_public.staff (
  user_id uuid PRIMARY KEY,  -- the Supabase account, which is in another database
  name text NOT NULL,
  active boolean NOT NULL DEFAULT true,
  role text NOT NULL DEFAULT 'employee' CHECK (role IN ('employee', 'manager')),
  added_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS intake_public.reviews (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  -- `publish` can give a job a new id: its reviews follow. A job with reviews can't be deleted.
  job_id uuid NOT NULL REFERENCES intake_public.jobs ON UPDATE CASCADE,
  run_started_at timestamptz NOT NULL,  -- the run it is about: publishing a new one keeps the job's id
  user_id uuid NOT NULL REFERENCES intake_public.staff,
  taken_at timestamptz NOT NULL DEFAULT now(),
  active_at timestamptz NOT NULL DEFAULT now(),
  decision text CHECK (decision IN ('approved', 'ask_office', 'rejected')),
  note text CHECK (note <> ''),
  follow_up_on date,  -- when a question to the doctor's office is due, by the clinic's calendar
  agent text CHECK (agent IN ('right', 'wrong', 'unsure')),  -- was the agent right?
  agent_wrong text[] CHECK (agent_wrong <@ ARRAY['patient', 'exam', 'insurance', 'documents', 'urgency', 'not_needed',
    'other']),
  decided_at timestamptz,
  closed_at timestamptz,  -- null while it is held or decided
  closed_why text CHECK (closed_why IN ('released', 'timed_out', 'reopened', 'rerun', 'followed_up')),
  closed_by uuid REFERENCES intake_public.staff,  -- who released or reopened it: its owner, or a manager
  -- A check that comes to NULL passes, so the last one relies on this one.
  CHECK (num_nulls(decision, note, decided_at, agent, agent_wrong) IN (0, 5)),
  CHECK ((follow_up_on IS NOT NULL) = (decision IS NOT DISTINCT FROM 'ask_office')),
  CHECK ((agent = 'wrong') = (cardinality(agent_wrong) > 0)),
  CHECK (num_nulls(closed_at, closed_why) IN (0, 2)),
  CHECK (closed_by IS NULL OR closed_at IS NOT NULL));
CREATE UNIQUE INDEX IF NOT EXISTS reviews_open ON intake_public.reviews (job_id) WHERE closed_at IS NULL;
"""
RIGHTS = f'GRANT USAGE ON SCHEMA intake_public TO {APP_ROLE};' + ''.join(f"""
ALTER TABLE intake_public.{table} ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS app ON intake_public.{table};
CREATE POLICY app ON intake_public.{table} TO {APP_ROLE} USING (true) WITH CHECK (true);
REVOKE ALL ON intake_public.{table} FROM {APP_ROLE};
GRANT {rights} ON intake_public.{table} TO {APP_ROLE};"""
    for table, rights in TABLES.items())

PUBLISHED = ('id', 'event_id', 'event', 'pdf_path', 'pdf_sha256', 'status', 'decision', 'output_md', 'error',
             'seconds', 'cost_usd', 'created_at', 'started_at', 'completed_at')


class LimitReached(Exception):
    """A limit refused the request. The message is safe to show the visitor."""


class Busy(LimitReached):
    """Only what is in progress stands in the way, so there may be room again in a minute."""


class MissingColumns(Exception):
    """A table is from an older version. The message names the columns, and is safe to print."""


def _missing_columns(conn: psycopg.Connection) -> list[str]:
    """The columns that SCHEMA has and the live tables lack: `IF NOT EXISTS` skips a whole table. To compare, SCHEMA is
    also created under another name, and rolled back. A table that doesn't exist yet lacks nothing."""
    with conn.transaction(force_rollback=True):
        conn.execute(SCHEMA.replace('intake_public', 'intake_public_expected'))
        return [row[0] for row in conn.execute("""
            SELECT table_name || '.' || column_name FROM information_schema.columns e
            WHERE table_schema = 'intake_public_expected' AND to_regclass('intake_public.' || table_name) IS NOT NULL
              AND NOT EXISTS (SELECT FROM information_schema.columns c
              WHERE c.table_schema = 'intake_public' AND (c.table_name, c.column_name) = (e.table_name, e.column_name))
            ORDER BY table_name, ordinal_position""")]


def init(conn: psycopg.Connection) -> None:
    """Create what is missing and give the server's login its rights; rows are kept. The role must exist already. Adds
    no column to a table that exists: if one is missing, nothing changes and `MissingColumns` names it."""
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('intake_public.init'))")
        if missing := _missing_columns(conn):  # first, because SCHEMA's indexes would fail on them
            raise MissingColumns(f'Nothing changed. These columns are missing in schema intake_public: '
                                 f'{", ".join(missing)}. Add them with ALTER TABLE, as SCHEMA in store.py has them, '
                                 'then run this again.')
        conn.execute(SCHEMA + RIGHTS)


def publish(conn: psycopg.Connection, job: dict) -> UUID:
    """Insert or replace the event's published result. It keeps the job's id, so links to it stay valid."""
    return conn.execute(f"""
        INSERT INTO intake_public.jobs ({', '.join(PUBLISHED)}) VALUES ({', '.join(f'%({c})s' for c in PUBLISHED)})
        ON CONFLICT (event_id) WHERE visitor IS NULL DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in PUBLISHED)}
        RETURNING id""", job | {'event': Jsonb(job['event'])}).fetchone()[0]


def _lock_today(conn: psycopg.Connection) -> date:
    """Today in UTC. Whoever checks a limit holds its lock until they commit, so no two of them see the same total."""
    return conn.execute("""
        SELECT day, pg_advisory_xact_lock(hashtext('intake_public.usage'), day - date '2000-01-01')
        FROM (SELECT (now() AT TIME ZONE 'utc')::date AS day) today""").fetchone()[0]


def _is_full(conn: psycopg.Connection, day: date, visitor: str | None, usd: float, cap: float) -> tuple[bool, bool]:
    """Whether `usd` more would pass `cap`, or nothing is left when `usd` is 0: without the money that requests in
    progress hold, and with it. For one visitor, or for everyone if None. NaN sorts above every number in Postgres."""
    return conn.execute("""
        SELECT used >= %(cap)s OR used + %(usd)s::numeric > %(cap)s,
               held >= %(cap)s OR held + %(usd)s::numeric > %(cap)s
        FROM (SELECT coalesce(sum(coalesce(actual_usd, reserved_usd)), 0) AS held,
                coalesce(sum(coalesce(actual_usd, reserved_usd))
                  FILTER (WHERE actual_usd IS NOT NULL OR created_at < now() - %(in_progress)s), 0) AS used
              FROM intake_public.usage
              WHERE day = %(day)s AND (%(visitor)s::text IS NULL OR visitor = %(visitor)s)) today""",
        {'cap': cap, 'usd': usd, 'in_progress': IN_PROGRESS, 'day': day, 'visitor': visitor}).fetchone()


def _check_budget(conn: psycopg.Connection, day: date, visitor: str, usd: float) -> None:
    """Refuse unless `usd` more fits in the day's money for everyone, and in this visitor's part of it."""
    full = [_is_full(conn, day, None, usd, DAILY_USD), _is_full(conn, day, visitor, usd, VISITOR_USD)]
    for (used_up, _), message in zip(full, USED_UP):
        if used_up:
            raise LimitReached(message)
    for (_, busy), message in zip(full, BUSY):
        if busy:
            raise Busy(message)


def create_run(conn: psycopg.Connection, event_id: str, pdf_path: str, pdf_sha256: str, visitor: str) -> UUID:
    """A visitor's new job, pending, which counts as one of their runs today unless it can't be started or the page
    turns out to be too busy for it. Its money is reserved later, by each attempt of the agent. Also deletes what is
    too old to keep."""
    if not visitor:
        raise ValueError('a run needs a visitor: a job without one is a published result')
    with conn.transaction():
        day = _lock_today(conn)
        runs = conn.execute("""SELECT count(*) FROM intake_public.jobs
            WHERE visitor = %s AND (created_at AT TIME ZONE 'utc')::date = %s
              AND NOT coalesce(error = ANY(%s), false)""", (visitor, day, [*BUSY, NOT_STARTED])).fetchone()[0]
        if runs >= RUNS_PER_DAY:
            raise LimitReached(f'You have used your {RUNS_PER_DAY} runs for today. Try again after midnight UTC.')
        with suppress(Busy):  # there may be room by the time it reserves
            _check_budget(conn, day, visitor, 0)
        delete_old(conn)
        return conn.execute("""INSERT INTO intake_public.jobs (event_id, pdf_path, pdf_sha256, visitor)
            VALUES (%s, %s, %s, %s) RETURNING id""", (event_id, pdf_path, pdf_sha256, visitor)).fetchone()[0]


def begin_step(conn: psycopg.Connection, job_id: UUID, step: str) -> dict | None:
    """The step's saved output if it is done. Otherwise None, and the step is marked started, once more if it was."""
    with conn.transaction():
        conn.execute("""UPDATE intake_public.jobs SET status = 'in_progress', current_step = %s,
            started_at = coalesce(started_at, now()) WHERE id = %s AND status IN ('pending', 'in_progress')""",
                     (step, job_id))
        conn.execute("""
            INSERT INTO intake_public.job_steps AS s (job_id, step) VALUES (%s, %s)
            ON CONFLICT (job_id, step) DO UPDATE SET attempts = s.attempts + 1, started_at = now()
            WHERE s.output IS NULL""", (job_id, step))
        return conn.execute('SELECT output FROM intake_public.job_steps WHERE job_id = %s AND step = %s',
                            (job_id, step)).fetchone()[0]


def end_step(conn: psycopg.Connection, job_id: UUID, step: str, output: dict, cost_usd: float | None = None) -> None:
    """Save the step's output. The first one stays: an attempt that was given up on can still end later."""
    conn.execute("""
        INSERT INTO intake_public.job_steps AS s (job_id, step, output, cost_usd, finished_at)
        VALUES (%s, %s, %s, %s, now())
        ON CONFLICT (job_id, step) DO UPDATE SET
          output = EXCLUDED.output, cost_usd = EXCLUDED.cost_usd, finished_at = EXCLUDED.finished_at
        WHERE s.output IS NULL""", (job_id, step, Jsonb(output), cost_usd))


def set_event(conn: psycopg.Connection, job_id: UUID, event: Event) -> None:
    conn.execute('UPDATE intake_public.jobs SET event = %s WHERE id = %s',
                 (Jsonb(event.model_dump(mode='json')), job_id))


def finish(conn: psycopg.Connection, job_id: UUID, output: dict) -> bool:
    """Complete the job with `output`, an agent Result as a dict. False if the job had already ended."""
    return conn.execute("""
        UPDATE intake_public.jobs SET status = 'completed', current_step = NULL, decision = %s, output_md = %s,
          seconds = %s, cost_usd = %s, completed_at = now()
        WHERE id = %s AND status IN ('pending', 'in_progress')""",
                        (DECISIONS.get(output['outcome']), output['markdown'], output['seconds'], output['cost_usd'],
                         job_id)).rowcount == 1


def fail(conn: psycopg.Connection, job_id: UUID, message: str) -> bool:
    """Fail the job, with a message the visitor will see. If the agent's answer was saved, which is all that counts,
    finish the job with it instead. False if the job had already ended."""
    answer = conn.execute("""SELECT output FROM intake_public.job_steps
        WHERE job_id = %s AND step = 'agent' AND output IS NOT NULL""", (job_id,)).fetchone()
    if answer:
        return finish(conn, job_id, answer[0])
    return conn.execute("""UPDATE intake_public.jobs SET status = 'failed', error = %s, completed_at = now()
        WHERE id = %s AND status IN ('pending', 'in_progress')""", (message, job_id)).rowcount == 1


def get_run(conn: psycopg.Connection, job_id: UUID) -> dict | None:
    """The job, a run or a published result, with its `steps` in the order they ran. Holds who started it."""
    cursor = conn.cursor(row_factory=dict_row)
    job = cursor.execute('SELECT * FROM intake_public.jobs WHERE id = %s', (job_id,)).fetchone()
    if job is None:
        return None
    steps = cursor.execute("""SELECT step, output, attempts, started_at, finished_at, cost_usd
        FROM intake_public.job_steps WHERE job_id = %s ORDER BY started_at""", (job_id,)).fetchall()
    return job | {'steps': steps}


def lost(job: dict, now: datetime | None = None) -> str | None:
    """What the page says about a job that nothing works on any more, or None. Such a job must not run later."""
    limit, since, message = LOST.get(job['status'], (None, '', None))
    return message if limit and (now or datetime.now(UTC)) - job[since] > limit else None


def get_active(conn: psycopg.Connection, job_id: UUID) -> dict | None:
    """The job, if it can still run. One that was lost is failed: the page shows it so, and has stopped asking."""
    with conn.transaction():
        conn.execute('SELECT 1 FROM intake_public.jobs WHERE id = %s FOR UPDATE', (job_id,))  # it could just start
        job = get_run(conn, job_id)
        if job is None or job['status'] not in ACTIVE:
            return None
        if message := lost(job):
            fail(conn, job_id, message)
            return None
        return job


def find(conn: psycopg.Connection, text: str, decision: str | None, everything: bool = False) -> tuple[int, list[dict]]:
    """How many published results match, and the newest of them, or `everything`, without their pages. Each word of
    `text` must start a word of the summary or the fax: "king" finds Ethan King, not smoking."""
    words = [rf'\m{word}' for word in re.findall(r'\w+', text)]
    rows = conn.cursor(row_factory=dict_row).execute("""
        SELECT id, event_id, event - 'pages' AS event, status, decision, output_md, error, count(*) OVER () AS total
        FROM intake_public.jobs
        WHERE visitor IS NULL AND (%(decision)s::text IS NULL OR decision = %(decision)s)
          AND concat_ws(' ', event_id, output_md, (SELECT string_agg(page->>'text', ' ')
                FROM jsonb_array_elements(event->'pages') page)) ~* ALL (%(words)s::text[])
        ORDER BY (event->>'received_at')::timestamptz DESC, event_id LIMIT %(limit)s""",
        {'decision': decision, 'words': words, 'limit': None if everything else MAX_FOUND}).fetchall()
    return rows[0]['total'] if rows else 0, [{k: v for k, v in row.items() if k != 'total'} for row in rows]


def reserve(conn: psycopg.Connection, visitor: str, kind: Literal['run', 'chat'], usd: float) -> int:
    """Set `usd` of the day's money aside before a model is called, and return the id to settle. For a chat it also
    counts the question; runs are counted by `create_run`, because one run can reserve more than once."""
    with conn.transaction():
        day = _lock_today(conn)
        if kind == 'chat':
            questions = conn.execute("""SELECT count(*) FROM intake_public.usage
                WHERE day = %s AND visitor = %s AND kind = 'chat'""", (day, visitor)).fetchone()[0]
            if questions >= QUESTIONS_PER_DAY:
                raise LimitReached(
                    f'You have asked your {QUESTIONS_PER_DAY} questions for today. Try again after midnight UTC.')
        _check_budget(conn, day, visitor, usd)
        return conn.execute("""INSERT INTO intake_public.usage (day, visitor, kind, reserved_usd)
            VALUES (%s, %s, %s, %s) RETURNING id""", (day, visitor, kind, usd)).fetchone()[0]


def settle(conn: psycopg.Connection, usage_id: int, usd: float | None) -> None:
    """Replace a reservation with the real cost. If that is unknown (None), the reservation stands."""
    conn.execute('UPDATE intake_public.usage SET actual_usd = %s WHERE id = %s', (usd, usage_id))


def delete_old(conn: psycopg.Connection, days: int = KEEP_DAYS) -> None:
    """Delete visitors' runs and chats, with their steps, messages and spending. Published results stay."""
    with conn.transaction():
        conn.execute("""DELETE FROM intake_public.jobs
            WHERE visitor IS NOT NULL AND created_at < now() - make_interval(days => %s)""", (days,))
        for table in ('chats', 'usage'):
            conn.execute(f'DELETE FROM intake_public.{table} WHERE created_at < now() - make_interval(days => %s)',
                         (days,))


def create_chat(conn: psycopg.Connection, visitor: str) -> UUID:
    """A new chat's id. Only this visitor may continue it."""
    return conn.execute('INSERT INTO intake_public.chats (visitor) VALUES (%s) RETURNING id', (visitor,)).fetchone()[0]


def load_messages(conn: psycopg.Connection, chat_id: UUID, visitor: str) -> list | None:
    """The model's messages from every turn so far, oldest first. None if this visitor has no such chat."""
    turns = conn.execute("""SELECT m.messages FROM intake_public.chats c
        LEFT JOIN intake_public.chat_messages m ON m.chat_id = c.id WHERE c.id = %s AND c.visitor = %s ORDER BY m.n""",
                         (chat_id, visitor)).fetchall()
    return [message for (messages,) in turns for message in messages or []] if turns else None


def append_turn(conn: psycopg.Connection, chat_id: UUID, messages: list, answer: dict,
                cost_usd: float | None = None) -> int:
    """Save a question and its answer as the chat's next turn, and return its number, from 1."""
    with conn.transaction():
        conn.execute('SELECT 1 FROM intake_public.chats WHERE id = %s FOR UPDATE', (chat_id,))  # one turn at a time
        return conn.execute("""
            INSERT INTO intake_public.chat_messages (chat_id, n, messages, answer, cost_usd)
            SELECT %s, coalesce(max(n), 0) + 1, %s, %s, %s FROM intake_public.chat_messages WHERE chat_id = %s
            RETURNING n""", (chat_id, Jsonb(messages), Jsonb(answer), cost_usd, chat_id)).fetchone()[0]


def count_turns(conn: psycopg.Connection, chat_id: UUID) -> int:
    return conn.execute('SELECT count(*) FROM intake_public.chat_messages WHERE chat_id = %s',
                        (chat_id,)).fetchone()[0]
