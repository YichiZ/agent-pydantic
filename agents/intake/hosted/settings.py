"""The hosted server's settings, read from the environment once, at start. A message about them names the variables,
never their values."""

import hashlib
import hmac
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

import psycopg
from httpx import URL, InvalidURL
from psycopg.conninfo import conninfo_to_dict

from agents.intake.hosted.activities import PRICED_MODEL

ALWAYS = ('DATABASE_URL', 'TEMPORAL_ADDRESS', 'INTAKE_SECRET', 'ALLOWED_ORIGIN', 'SUPABASE_URL',
          'SUPABASE_PUBLISHABLE_KEY')
ON_CLOUD_RUN = ('OPENAI_API_KEY', 'LOGFIRE_TOKEN', 'TEMPORAL_NAMESPACE', 'TEMPORAL_API_KEY', 'GOOGLE_FHIR_STORE',
                'TASKS_QUEUE', 'PUBLIC_URL')
OPTIONAL = ('INTAKE_MODEL', 'INTAKE_PAUSED')
MODEL = f'openai:{PRICED_MODEL}'
MIN_SECRET = 32  # characters. Anyone who guessed it could call /internal/work.
ENCRYPTED = ('require', 'verify-ca', 'verify-full')  # Postgres's default goes on in plain text if TLS is refused
QUEUE = re.compile(r'projects/[^/\s]+/locations/[^/\s]+/queues/[\w-]+')


class SettingsError(Exception):
    """The server can't start. The message is safe to print."""


def cleaned(environ: Mapping[str, str]) -> dict[str, str]:
    """Our variables without the newline a secret can end in. OpenAI, Logfire and Postgres read theirs themselves."""
    return {name: environ[name].strip() for name in (*ALWAYS, *ON_CLOUD_RUN, *OPTIONAL) if name in environ}


@dataclass(frozen=True)
class Settings:
    allowed_origin: str
    temporal_address: str
    work_secret: str = field(repr=False)  # what Cloud Tasks sends us
    supabase_url: str
    supabase_key: str = field(repr=False)
    temporal_namespace: str = 'default'
    temporal_api_key: str | None = field(default=None, repr=False)
    model: str = MODEL
    tasks_queue: str | None = None  # None: runs happen in this process, for local development
    public_url: str = ''
    paused: bool = False


def _is_encrypted(database_url: str) -> bool:
    try:
        return conninfo_to_dict(database_url).get('sslmode') in ENCRYPTED
    except psycopg.Error:  # its message quotes the address
        return False


def supabase_url(value: str) -> str:
    """The address without its last slash. People's tokens go there, so never unencrypted, except on this machine."""
    try:
        url = URL(value)
    except InvalidURL:
        url = URL('')
    if not url.host or not (url.scheme == 'https' or url.scheme == 'http' and url.host in ('localhost', '127.0.0.1')):
        raise SettingsError('SUPABASE_URL must be an https address')
    return value.rstrip('/')


def _check(env: Mapping[str, str], hosted: bool) -> None:
    model = env.get('INTAKE_MODEL') or MODEL
    needed = ALWAYS + (ON_CLOUD_RUN if hosted else ())
    if model.startswith('openai:') and not hosted:
        needed += ('OPENAI_API_KEY',)
    if env.get('TASKS_QUEUE') and not hosted:
        needed += ('PUBLIC_URL',)
    if missing := [name for name in needed if not env.get(name)]:
        raise SettingsError(f'Missing environment variables: {", ".join(missing)}')
    if len(env['INTAKE_SECRET']) < MIN_SECRET:
        raise SettingsError(f'INTAKE_SECRET must have at least {MIN_SECRET} characters')
    if env.get('TASKS_QUEUE') and not QUEUE.fullmatch(env['TASKS_QUEUE']):
        raise SettingsError('TASKS_QUEUE must look like projects/P/locations/L/queues/Q')
    if hosted and not _is_encrypted(env['DATABASE_URL']):
        raise SettingsError(f'DATABASE_URL must be a Postgres address with sslmode={", ".join(ENCRYPTED[:2])} or '
                            f'{ENCRYPTED[2]} on Cloud Run')
    if hosted and model != MODEL:  # the daily limit counts in this model's prices
        raise SettingsError(f'INTAKE_MODEL must be {MODEL} on Cloud Run')


def load(environ: Mapping[str, str] = os.environ) -> Settings:
    env = cleaned(environ)
    _check(env, hosted='K_SERVICE' in environ)  # Cloud Run sets it
    return Settings(
        allowed_origin=env['ALLOWED_ORIGIN'].rstrip('/'), temporal_address=env['TEMPORAL_ADDRESS'],
        work_secret=hmac.digest(env['INTAKE_SECRET'].encode(), b'work', hashlib.sha256).hex(),
        supabase_url=supabase_url(env['SUPABASE_URL']), supabase_key=env['SUPABASE_PUBLISHABLE_KEY'],
        temporal_namespace=env.get('TEMPORAL_NAMESPACE') or 'default',
        temporal_api_key=env.get('TEMPORAL_API_KEY') or None, model=env.get('INTAKE_MODEL') or MODEL,
        tasks_queue=env.get('TASKS_QUEUE') or None, public_url=env.get('PUBLIC_URL', '').rstrip('/'),
        paused=env.get('INTAKE_PAUSED', '').lower() not in ('', '0', 'false', 'no'))
