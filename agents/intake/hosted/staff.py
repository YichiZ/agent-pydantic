"""Who may use the app: a Supabase account that is also in the staff table. Both are asked on every request, so signing
out, being switched off or a new role works at once. Anyone can have an account there, so an account alone gives
nothing."""

import logging
import re
from collections.abc import Callable
from contextlib import AbstractContextManager
from uuid import UUID

import httpx
import psycopg
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

# An access token is three parts in base64url. Anything else never reaches Supabase.
BEARER = re.compile(r'bearer ([\w-]+\.[\w-]+\.[\w-]+)', re.IGNORECASE | re.ASCII)
MAX_HEADER = 8000  # characters
TIMEOUT_S = 5
OPEN = ('/health', '/internal/work')  # the second checks its own secret
SIGN_IN = 'Sign in first.'
ENDED = 'Your session has ended. Sign in again.'
NO_ACCESS = 'This account has no access here.'
UNREACHABLE = "Your sign-in can't be checked right now. Try again."
log = logging.getLogger('intake')


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(401, message, {'WWW-Authenticate': 'Bearer'})


def bearer(headers: Headers) -> str | None:
    """The token a request carries, if it has the form of one. Nobody has checked it yet."""
    header = headers.get('authorization', '')
    match = BEARER.fullmatch(header) if len(header) <= MAX_HEADER else None
    return match[1] if match else None


def _unreachable(why: object) -> HTTPException:
    log.error('Supabase could not check a sign-in: %s', why)
    return HTTPException(503, UNREACHABLE)


class Staff:
    """Every route's dependency: the caller as `{id, name, role}`, or a refusal. The app asks it for all its routes, so
    a new one can't be forgotten; those in OPEN get an empty dict. `transport` is for tests."""

    def __init__(self, url: str, key: str, database: Callable[[], AbstractContextManager[psycopg.Connection]],
                 transport: httpx.AsyncBaseTransport | None = None):
        self._url, self._database = f'{url}/auth/v1/user', database
        self._client = httpx.AsyncClient(headers={'apikey': key}, timeout=TIMEOUT_S, transport=transport)

    async def close(self) -> None:
        await self._client.aclose()

    async def _user_id(self, token: str) -> UUID:
        """The account Supabase says the token belongs to. Waits without a thread or a database connection."""
        try:
            response = await self._client.get(self._url, headers={'Authorization': f'Bearer {token}'})
        except httpx.HTTPError as e:
            raise _unreachable(type(e).__name__) from None
        if response.status_code in (400, 403):
            raise _unauthorized(ENDED)
        if response.status_code != 200:  # 401 is about our own key, not the caller's token
            raise _unreachable(response.status_code)
        try:
            return UUID(response.json()['id'])
        except (ValueError, KeyError, TypeError, AttributeError):
            raise _unreachable('an answer without an id') from None

    def _find(self, user_id: UUID) -> dict | None:
        with self._database() as conn:
            row = conn.execute('SELECT name, role FROM intake_public.staff WHERE user_id = %s AND active',
                               (user_id,)).fetchone()
        return {'id': user_id, 'name': row[0], 'role': row[1]} if row else None

    async def __call__(self, request: Request) -> dict:
        if request.scope['path'] in OPEN:  # not request.url, which the caller's Host header can change
            return {}
        token = bearer(request.headers)
        if token is None:
            raise _unauthorized(SIGN_IN)
        person = await run_in_threadpool(self._find, await self._user_id(token))
        if person is None:
            raise HTTPException(403, NO_ACCESS)
        return person
