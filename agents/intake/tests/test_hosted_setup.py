"""The hosted server's settings, and the script that prepares its database and its staff list."""

import json
from uuid import UUID

import httpx
import pytest
from psycopg.types.json import Jsonb

from agents.intake.hosted import store
from agents.intake.hosted.settings import SettingsError, cleaned, load
from agents.intake.hosted.setup import EVENTS, main
from agents.intake.pdf import sha256
from agents.intake.tests.conftest import DATABASE_URL_TEST
from agents.intake.tests.test_agent import EVENT, REVIEW

SECRET = 'a-test-secret-of-more-than-32-characters'
LOCAL = {'DATABASE_URL': 'postgres://db', 'TEMPORAL_ADDRESS': 'localhost:7233', 'INTAKE_SECRET': SECRET,
         'ALLOWED_ORIGIN': 'http://localhost:5173', 'INTAKE_MODEL': 'openai-codex:gpt-6.1-terra',
         'SUPABASE_URL': 'https://x.supabase.co/', 'SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_k'}
CLOUD = LOCAL | {
    'DATABASE_URL': 'postgresql://u:hidden@db/x?sslmode=require',
    'K_SERVICE': 'intake', 'OPENAI_API_KEY': 'k', 'LOGFIRE_TOKEN': 't', 'TEMPORAL_NAMESPACE': 'n',
    'TEMPORAL_API_KEY': 'a', 'GOOGLE_FHIR_STORE': 'https://fhir', 'PUBLIC_URL': 'https://api.example',
    'TASKS_QUEUE': 'projects/p/locations/l/queues/q', 'INTAKE_MODEL': 'openai:gpt-6.1-terra'}


def test_local_settings():
    settings = load(LOCAL)
    assert (settings.temporal_namespace, settings.temporal_api_key, settings.tasks_queue) == ('default', None, None)
    assert SECRET not in settings.work_secret + repr(settings)


def test_a_secret_can_end_in_a_newline():
    with_newlines = {name: f'{value}\n' for name, value in CLOUD.items()}
    assert load(with_newlines) == load(CLOUD)
    assert cleaned(with_newlines)['OPENAI_API_KEY'] == 'k'


@pytest.mark.parametrize('name', sorted(set(CLOUD) - {'K_SERVICE', 'INTAKE_MODEL'}))
@pytest.mark.parametrize('value', [None, ' \n'])
def test_cloud_run_needs_every_setting(name, value):
    env = {k: v for k, v in CLOUD.items() if k != name} | ({name: value} if value else {})
    with pytest.raises(SettingsError) as e:
        load(env)
    assert str(e.value) == f'Missing environment variables: {name}'


@pytest.mark.parametrize(('env', 'message'), [
    (LOCAL | {'INTAKE_MODEL': 'openai:gpt-6.1-terra'}, 'OPENAI_API_KEY'),
    (LOCAL | {'INTAKE_SECRET': 'short-one'}, 'at least 32'),
    (LOCAL | {'TASKS_QUEUE': CLOUD['TASKS_QUEUE']}, 'PUBLIC_URL'),
    (CLOUD | {'TASKS_QUEUE': 'my-queue'}, 'TASKS_QUEUE must'),
    (CLOUD | {'INTAKE_MODEL': 'openai:gpt-9-dear'}, 'INTAKE_MODEL must'),
    *((CLOUD | {'DATABASE_URL': f'postgresql://u:hidden@db/x{end}'}, 'DATABASE_URL must')
      for end in ('', '?sslmode=prefer', '?sslmode=disable', '?sslmode=require&sslmode=allow', '?hidden')),
    (CLOUD | {'DATABASE_URL': 'hidden'}, 'DATABASE_URL must')])
def test_wrong_settings_name_the_variable_and_not_its_value(env, message):
    with pytest.raises(SettingsError, match=message) as e:
        load(env)
    assert not any(value in str(e.value) for value in ('short-one', 'dear', 'my-queue', 'hidden'))


@pytest.mark.parametrize('mode', ['require', 'verify-ca', 'verify-full'])
def test_cloud_run_takes_an_encrypted_database(mode):
    load(CLOUD | {'DATABASE_URL': f'postgresql://u:p@db/x?sslmode={mode}'})
    load(CLOUD | {'DATABASE_URL': f'host=db sslmode={mode}'})


@pytest.mark.parametrize(('value', 'paused'), [('1', True), ('true\n', True), ('0', False), ('', False)])
def test_paused(value, paused):
    assert load(LOCAL | {'INTAKE_PAUSED': value}).paused is paused


def test_signing_in_is_never_optional():
    for name in ('SUPABASE_URL', 'SUPABASE_PUBLISHABLE_KEY'):
        with pytest.raises(SettingsError, match=f'^Missing environment variables: {name}$'):
            load(LOCAL | {name: ''})
    with pytest.raises(SettingsError, match='SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY$'):
        load({name: value for name, value in LOCAL.items() if 'SUPABASE' not in name})
    settings = load(LOCAL)
    assert (settings.supabase_url, settings.supabase_key) == ('https://x.supabase.co', 'sb_publishable_k')
    assert load(LOCAL | {'SUPABASE_URL': 'http://127.0.0.1:54321'}).supabase_url


@pytest.mark.parametrize('url', ['http://hidden.co', 'hidden.co', 'https://', 'http://localhost.hidden.co',
                                 'http://[hidden'])
def test_wrong_supabase_address(url):
    with pytest.raises(SettingsError, match='SUPABASE_URL must') as e:
        load(LOCAL | {'SUPABASE_URL': url})
    assert 'hidden' not in str(e.value)


@pytest.fixture
def owner(database, public_database, monkeypatch):
    """The owner's connection, with a result for every sample."""
    monkeypatch.setenv('DATABASE_URL', DATABASE_URL_TEST)
    for path in EVENTS.glob('*.pdf'):
        database.execute("""INSERT INTO healthcare_intake.jobs
            (event_id, event, pdf_path, pdf_sha256, status, output_md, decision)
            VALUES (%s, %s, '/Users/me/fax.pdf', %s, 'completed', %s, 'needs_review')""",
                         (path.stem, Jsonb(EVENT.model_dump(mode='json')), sha256(path), REVIEW))
    return database


def test_publish_twice(owner, capsys):
    assert [main(['init']), main(['publish']), main(['publish'])] == [0, 0, 0]
    assert '42 results published.' in capsys.readouterr().out
    rows = owner.execute('SELECT event_id, pdf_path, visitor FROM intake_public.jobs').fetchall()
    assert len(rows) == 42
    assert all(row == (row[0], f'/app/agents/intake/events/{row[0]}.pdf', None) for row in rows)
    published, original = (owner.execute(f'SELECT id FROM {schema}.jobs ORDER BY id').fetchall()
                           for schema in ('intake_public', 'healthcare_intake'))
    assert published == original


@pytest.mark.parametrize('change', ['DELETE FROM healthcare_intake.jobs',
                                    "UPDATE healthcare_intake.jobs SET status = 'failed'",
                                    "UPDATE healthcare_intake.jobs SET pdf_sha256 = 'x'"])
def test_publish_all_or_nothing(owner, capsys, change):
    owner.execute(f"{change} WHERE event_id = 'fax-2026-12-21-0812'")
    assert main(['publish']) == 1
    assert 'fax-2026-12-21-0812' in capsys.readouterr().err
    assert owner.execute('SELECT count(*) FROM intake_public.jobs').fetchone() == (0,)


def test_init_says_which_column_is_missing(owner, capsys):
    owner.execute('ALTER TABLE intake_public.reviews DROP COLUMN closed_by')
    assert main(['init']) == 1
    out = capsys.readouterr()
    assert 'reviews.closed_by' in out.err and 'ready' not in out.out


def test_init_without_the_login(database, monkeypatch, capsys):
    monkeypatch.setenv('DATABASE_URL', DATABASE_URL_TEST)
    database.execute(f'DROP SCHEMA IF EXISTS intake_public CASCADE; DROP ROLE IF EXISTS {store.APP_ROLE}')
    assert main(['init']) == 1
    assert store.APP_ROLE in capsys.readouterr().err


# --- the staff list ---

ANA, KEY = str(UUID(int=1)), 'sb_secret_hidden'


def account(email: str, number: int = 1, confirmed: bool = True, **metadata) -> dict:
    return {'id': str(UUID(int=number)), 'email': email, 'app_metadata': {'provider': 'email'} | metadata,
            'email_confirmed_at': '2026-01-01T00:00:00Z' if confirmed else None}


class FakeAdmin:
    """Supabase's Admin API for accounts, two to a page. Like the real one it merges app_metadata."""

    def __init__(self, *users: dict):
        self.users = {user['id']: user for user in users}
        self.calls, self.reset, self.forgets, self.status = [], [], False, 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers['apikey'] == KEY and request.headers['authorization'] == f'Bearer {KEY}'
        assert '@' not in str(request.url)
        user_id = request.url.path.removeprefix('/auth/v1/admin/users').strip('/')
        self.calls.append(request.method)
        if self.status != 200:
            return httpx.Response(self.status, text='hidden detail')
        body = json.loads(request.content or '{}')
        if request.method == 'POST':
            assert body.pop('email_confirm') is True and 'password' not in body
            user_id = str(UUID(int=99))
            self.users[user_id] = account(body['email'], 99, **body['app_metadata'])
        elif request.method == 'PUT' and not self.forgets:
            if 'password' in body:
                assert len(body.pop('password')) > 40
                self.reset.append(user_id)
            assert set(body) == {'app_metadata'}
            user = self.users[user_id]
            self.users[user_id] = user | {'app_metadata': user['app_metadata'] | body['app_metadata']}
        elif not user_id:
            start = (int(request.url.params['page']) - 1) * 2
            return httpx.Response(200, json={'users': list(self.users.values())[start:start + 2]})
        return httpx.Response(200, json=self.users[user_id])


@pytest.fixture
def staff(database, public_database, monkeypatch):
    """`staff(admin, 'add', ...)` runs the command as the owner."""
    for name, value in {'DATABASE_URL': DATABASE_URL_TEST, 'SUPABASE_URL': 'https://x.supabase.co',
                        'SUPABASE_SECRET_KEY': f'{KEY}\n'}.items():
        monkeypatch.setenv(name, value)
    return lambda admin, *args: main(['staff', *args], httpx.MockTransport(admin))


def on_the_list(conn) -> list[tuple]:
    return conn.execute('SELECT user_id::text, name, active FROM intake_public.staff ORDER BY added_at').fetchall()


def test_add_someone_new(staff, database, capsys):
    admin = FakeAdmin()
    assert staff(admin, 'add', 'Ana@Clinic.example', 'Ana') == 0
    [user] = admin.users.values()
    assert (user['email'], user['app_metadata']['never_delete']) == ('ana@clinic.example', True)
    assert on_the_list(database) == [(user['id'], 'Ana', True)]
    assert staff(admin, 'list') == 0
    printed = capsys.readouterr()
    assert 'Ana' in printed.out and 'hidden' not in printed.out + printed.err


def test_add_an_existing_account_from_a_later_page(staff, database):
    others = [account(f'{n}ana@clinic.example', n) for n in range(2, 7)]
    admin = FakeAdmin(*others, account('ana@clinic.example', plan='premium'))
    assert staff(admin, 'add', 'ana@clinic.example', 'Ana') == 0
    assert 'POST' not in admin.calls
    assert admin.users[ANA]['app_metadata'] == {'provider': 'email', 'plan': 'premium', 'never_delete': True}
    assert on_the_list(database) == [(ANA, 'Ana', True)]


@pytest.mark.parametrize(('change', 'message'), [
    ({'users': {ANA: account('ana@clinic.example', confirmed=False)}}, "isn't confirmed"),
    ({'forgets': True}, 'never_delete'), ({'status': 500}, '500'), ({'status': 401}, '401')])
def test_add_stops_before_the_staff_list(staff, database, capsys, change, message):
    admin = FakeAdmin(account('ana@clinic.example'))
    vars(admin).update(change)
    assert staff(admin, 'add', 'ana@clinic.example', 'Ana') == 1
    assert on_the_list(database) == []
    printed = capsys.readouterr()
    assert message in printed.err and 'hidden' not in printed.out + printed.err


def test_only_a_newcomers_old_password_stops_working(staff):
    """A stranger can sign up with an employee's address first, and wait for them to confirm it."""
    admin = FakeAdmin(account('ana@example.com', 1))
    assert staff(admin, 'add', 'ana@example.com', 'Ana') == 0
    assert staff(admin, 'off', 'ana@example.com') == 0
    assert staff(admin, 'add', 'ana@example.com', 'Ana B') == 0
    assert admin.reset == [str(UUID(int=1))]


def test_an_unconfirmed_account_is_not_changed(staff):
    admin = FakeAdmin(account('ana@clinic.example', confirmed=False))
    staff(admin, 'add', 'ana@clinic.example', 'Ana')
    assert set(admin.calls) == {'GET'}


def test_off_and_on_again(staff, database, capsys):
    admin = FakeAdmin(account('ana@clinic.example'), account('ben@clinic.example', 2))
    assert staff(admin, 'off', 'ana@clinic.example') == 1  # not on the list
    staff(admin, 'add', 'ana@clinic.example', 'Ana')
    assert staff(admin, 'off', 'ANA@clinic.example') == 0
    assert on_the_list(database) == [(ANA, 'Ana', False)]
    assert staff(admin, 'off', 'nobody@clinic.example') == 1
    assert staff(admin, 'add', 'ana@clinic.example', 'Ana B') == 0
    assert on_the_list(database) == [(ANA, 'Ana B', True)]


def test_a_role_is_what_the_last_add_said(staff, database, capsys):
    admin = FakeAdmin(account('ana@clinic.example'))
    for flags, role in (([], 'employee'), (['--manager'], 'manager'), ([], 'employee')):
        assert staff(admin, 'add', 'ana@clinic.example', 'Ana', *flags) == 0
        assert role in capsys.readouterr().out
        assert database.execute('SELECT name, role FROM intake_public.staff').fetchall() == [('Ana', role)]
        assert staff(admin, 'list') == 0
        assert role in capsys.readouterr().out
    assert admin.reset == [ANA]  # a new role doesn't end anyone's password


@pytest.mark.parametrize('args', [('ana', 'Ana'), ('ana@clinic.example', ' ')])
def test_add_checks_what_was_typed(staff, args):
    admin = FakeAdmin()
    assert staff(admin, 'add', *args) == 1
    assert admin.calls == []


def test_staff_needs_its_settings(staff, monkeypatch, capsys):
    monkeypatch.setenv('SUPABASE_URL', 'http://x.supabase.co')  # the secret key would travel in plain text
    assert staff(FakeAdmin(), 'off', 'ana@clinic.example') == 1
    monkeypatch.delenv('SUPABASE_SECRET_KEY')
    assert staff(FakeAdmin(), 'off', 'ana@clinic.example') == 1
    assert 'SUPABASE_SECRET_KEY' in capsys.readouterr().err
    assert staff(FakeAdmin(), 'list') == 0  # needs only the database


def test_supabase_cannot_be_reached(staff, capsys):
    def down(_request):
        raise httpx.ConnectError('hidden')

    assert staff(down, 'add', 'ana@clinic.example', 'Ana') == 1
    assert 'hidden' not in capsys.readouterr().err
