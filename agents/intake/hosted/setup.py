"""Run by hand, with the database owner's DATABASE_URL: the server's own login can do none of this.

    python -m agents.intake.hosted.setup init       create schema intake_public and give the server's login its rights
    python -m agents.intake.hosted.setup publish    copy the committed samples' results from healthcare_intake
    python -m agents.intake.hosted.setup staff add EMAIL NAME [--manager]    let someone use the app
    python -m agents.intake.hosted.setup staff off EMAIL                     stop them, at once
    python -m agents.intake.hosted.setup staff list

To change a role, repeat `staff add` with or without --manager.
`staff add` and `staff off` also need SUPABASE_URL and SUPABASE_SECRET_KEY."""

import argparse
import os
import re
import sys
from itertools import count
from pathlib import Path
from secrets import token_urlsafe

import httpx
import psycopg
from psycopg.rows import dict_row

from agents.intake import jobs
from agents.intake.hosted import store
from agents.intake.hosted.settings import SettingsError, supabase_url
from agents.intake.hosted.views import EVENTS
from agents.intake.pdf import sha256

IMAGE_EVENTS = Path('/app/agents/intake/events')  # where the Dockerfile puts them
PER_PAGE = 1000  # accounts
NEVER_DELETE = {'never_delete': True}  # tutor.cleanup_accounts skips an account with this in its app_metadata


class NotReady(Exception):
    """The command can't do what was asked. The message is safe to print."""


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


def _settings() -> tuple[str, str]:
    url, key = (os.environ.get(name, '').strip() for name in ('SUPABASE_URL', 'SUPABASE_SECRET_KEY'))
    if not (url and key):
        raise NotReady('Set SUPABASE_URL and SUPABASE_SECRET_KEY first.')
    return supabase_url(url), key


class Accounts:
    """Supabase's Admin API for accounts. Its errors can repeat what was sent, so only their status is shown."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        url, key = _settings()
        self._client = httpx.Client(base_url=f'{url}/auth/v1/admin/users', transport=transport, timeout=15,
                                    headers={'apikey': key, 'Authorization': f'Bearer {key}'})

    def _call(self, method: str, path: str = '', **request) -> dict:
        try:
            response = self._client.request(method, path, **request)
        except httpx.HTTPError as e:
            raise NotReady(f"Supabase can't be reached ({type(e).__name__}). Nothing added or changed here.") from None
        if not response.is_success:
            raise NotReady(f'Supabase refused ({response.status_code}). Nothing added or changed here.')
        return response.json()

    def find(self, email: str) -> dict | None:
        """Goes through every account: the API's own search also finds parts, and would put the address in a URL."""
        found = {}
        for page in count(1):
            users = self._call('GET', params={'page': page, 'per_page': PER_PAGE})['users']
            if not users:
                break
            found |= {user['id']: user for user in users if (user.get('email') or '').lower() == email}
        if len(found) > 1:
            raise NotReady('More than one account has this email address. Nothing added or changed here.')
        return next(iter(found.values()), None)

    def protected(self, email: str, staff: set[str]) -> dict:
        """The account, new if there is none, once Supabase confirms that the tutor's clean-up will never delete it. One
        that isn't in `staff` yet gets a random password, which also ends its sessions: a stranger may have signed up
        with this address and a password of their own before its owner confirmed it."""
        user = self.find(email)
        if user is None:  # without a password: they choose one through "Forgot password"
            user = self._call('POST', json={'email': email, 'email_confirm': True, 'app_metadata': NEVER_DELETE})
        elif not user.get('email_confirmed_at'):  # anyone can sign up with someone else's address
            raise NotReady("This account's email address isn't confirmed, so it may not be theirs. Not added.")
        else:
            change = {} if user['id'] in staff else {'password': token_urlsafe(32)}
            self._call('PUT', f'/{user["id"]}', json=change | {'app_metadata': NEVER_DELETE})  # merged into what is there
        saved = self._call('GET', f'/{user["id"]}')
        if saved['app_metadata'].get('never_delete') is not True or not saved.get('email_confirmed_at'):
            raise NotReady('Supabase did not keep the never_delete mark. Not added.')
        return saved


def _email(text: str) -> str:
    email = text.strip().lower()  # as Supabase stores it
    if not re.fullmatch(r'[^@\s]+@[^@\s]+', email):
        raise NotReady('That is not an email address.')
    return email


def add_staff(email: str, name: str, role: str, transport: httpx.BaseTransport | None = None) -> str:
    """Also switches someone on again, or changes their name or role."""
    email, name = _email(email), name.strip()
    if not name or not name.isprintable():
        raise NotReady('Give the name that the others will see.')
    with jobs.connect() as conn:
        staff = {row[0] for row in conn.execute('SELECT user_id::text FROM intake_public.staff')}
    user = Accounts(transport).protected(email, staff)
    with jobs.connect() as conn:
        conn.execute("""INSERT INTO intake_public.staff (user_id, name, role) VALUES (%s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE SET name = EXCLUDED.name, role = EXCLUDED.role, active = true""",
                     (user['id'], name, role))
    if user['id'] in staff:
        return f'{name} can use the app as {role}.'
    return (f'{name} can use the app as {role} after choosing a password through "Forgot password". '
            'A password this account already had, in the tutor too, no longer works.')


def switch_off(email: str, transport: httpx.BaseTransport | None = None) -> str:
    """Their account and their reviews stay."""
    user = Accounts(transport).find(_email(email))
    if user is None:
        raise NotReady('No account has this email address.')
    with jobs.connect() as conn:
        row = conn.execute('UPDATE intake_public.staff SET active = false WHERE user_id = %s RETURNING name',
                           (user['id'],)).fetchone()
    if row is None:
        raise NotReady('This account is not on the staff list.')
    return f'{row[0]} can no longer use the app.'


def list_staff() -> str:
    with jobs.connect() as conn:
        rows = conn.execute('SELECT active, role, added_at::date, user_id, name FROM intake_public.staff ORDER BY name')
        return '\n'.join(f'{"on " if active else "off"}  {role:8}  {added}  {user_id}  {name}'
                         for active, role, added, user_id, name in rows) or 'Nobody is on the staff list.'


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog='python -m agents.intake.hosted.setup', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init')
    commands.add_parser('publish')
    staff = commands.add_parser('staff').add_subparsers(dest='action', required=True)
    add = staff.add_parser('add')
    add.add_argument('email')
    add.add_argument('name')
    add.add_argument('--manager', action='store_const', const='manager', default='employee', dest='role',
                     help='without it they are an employee, even if they were a manager before')
    staff.add_parser('off').add_argument('email')
    staff.add_parser('list')
    return parser.parse_args(argv)


def _run(args: argparse.Namespace, transport: httpx.BaseTransport | None) -> str:
    if args.command == 'staff':
        if args.action == 'add':
            return add_staff(args.email, args.name, args.role, transport)
        return switch_off(args.email, transport) if args.action == 'off' else list_staff()
    with jobs.connect() as conn:
        if args.command == 'init':
            store.init(conn)
            return 'Schema intake_public is ready.'
        return f'{publish(conn)} results published.'


def main(argv: list[str] | None = None, transport: httpx.BaseTransport | None = None) -> int:
    """`transport` is for tests, which stand in for Supabase."""
    args = _arguments(argv)
    try:
        print(_run(args, transport))
    except psycopg.errors.UndefinedObject:
        print(f'The login {store.APP_ROLE} does not exist yet: create it first, as the README says.', file=sys.stderr)
        return 1
    except (NotReady, SettingsError, jobs.Unavailable, store.MissingColumns) as e:
        print(e, file=sys.stderr)
        return 1
    except psycopg.Error as e:  # its message can name the server
        print(f'The database refused: {type(e).__name__}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
