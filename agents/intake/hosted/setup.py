"""Run by hand, with the database owner's DATABASE_URL: the server's own login can do neither.

    python -m agents.intake.hosted.setup init       create schema intake_public and give the server's login its rights
    python -m agents.intake.hosted.setup publish    copy the committed samples' results from healthcare_intake"""

import argparse
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from agents.intake import jobs
from agents.intake.hosted import store
from agents.intake.hosted.views import EVENTS
from agents.intake.pdf import sha256

IMAGE_EVENTS = Path('/app/agents/intake/events')  # where the Dockerfile puts them


class NotReady(Exception):
    """The results can't be published yet. The message is safe to print."""


def _problem(pdf: Path, row: dict | None) -> str | None:
    if row is None:
        return 'has no result'
    if row['status'] != 'completed':
        return f'is {row["status"]}'
    return None if row['pdf_sha256'] == sha256(pdf) else 'was run on another PDF'


def publish(conn: psycopg.Connection, events: Path = EVENTS) -> int:
    """Publish every sample's result, or none of them. Returns how many."""
    pdfs = {pdf.stem: pdf for pdf in sorted(events.glob('*.pdf'))}
    with conn.transaction():
        rows = {row['event_id']: row for row in conn.cursor(row_factory=dict_row).execute(
            'SELECT * FROM healthcare_intake.jobs WHERE event_id = ANY(%s)', (list(pdfs),)).fetchall()}
        problems = [f'{name} {problem}' for name, pdf in pdfs.items() if (problem := _problem(pdf, rows.get(name)))]
        if problems:
            raise NotReady(f'Nothing published. Run these again first: {"; ".join(problems)}')
        for name, pdf in pdfs.items():
            store.publish(conn, rows[name] | {'pdf_path': str(IMAGE_EVENTS / pdf.name)})
    return len(pdfs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m agents.intake.hosted.setup', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=('init', 'publish'))
    command = parser.parse_args(argv).command
    try:
        with jobs.connect() as conn:
            if command == 'init':
                store.init(conn)
                print('Schema intake_public is ready.')
            else:
                print(f'{publish(conn)} results published.')
    except psycopg.errors.UndefinedObject:
        print(f'The login {store.APP_ROLE} does not exist yet: create it first, as the README says.', file=sys.stderr)
        return 1
    except (NotReady, jobs.Unavailable) as e:
        print(e, file=sys.stderr)
        return 1
    except psycopg.Error as e:  # its message can name the server
        print(f'The database refused: {type(e).__name__}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
