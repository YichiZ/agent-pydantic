"""The hosted server's settings, and the script that prepares its database."""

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
         'ALLOWED_ORIGIN': 'http://localhost:5173', 'INTAKE_MODEL': 'openai-codex:gpt-6.1-terra'}
CLOUD = LOCAL | {
    'DATABASE_URL': 'postgresql://u:hidden@db/x?sslmode=require',
    'K_SERVICE': 'intake', 'OPENAI_API_KEY': 'k', 'LOGFIRE_TOKEN': 't', 'TEMPORAL_NAMESPACE': 'n',
    'TEMPORAL_API_KEY': 'a', 'GOOGLE_FHIR_STORE': 'https://fhir', 'PUBLIC_URL': 'https://api.example',
    'TASKS_QUEUE': 'projects/p/locations/l/queues/q', 'INTAKE_MODEL': 'openai:gpt-6.1-terra'}


def test_local_settings():
    settings = load(LOCAL)
    assert (settings.temporal_namespace, settings.temporal_api_key, settings.tasks_queue) == ('default', None, None)
    assert settings.work_secret != settings.visitor_key.hex()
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


def test_init_without_the_login(database, monkeypatch, capsys):
    monkeypatch.setenv('DATABASE_URL', DATABASE_URL_TEST)
    database.execute(f'DROP SCHEMA IF EXISTS intake_public CASCADE; DROP ROLE IF EXISTS {store.APP_ROLE}')
    assert main(['init']) == 1
    assert store.APP_ROLE in capsys.readouterr().err
