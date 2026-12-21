"""The six read queries over the world, and what "mine" and "team" mean for the asking user.

Every query takes a `Ctx`: the world connection, the asking user and the clock. Nothing dated after `ctx.now` is
returned. Rows are new dicts with JSON-text columns decoded and None or empty values dropped; every row has an `id`.
A result that refers to people by id without listing them carries `names`, mapping each such id to a name.
Stored times carry mixed UTC offsets (-07:00, -08:00, Z), so they are compared as instants with `julianday`, never as
raw strings. A bare date (documents, account-team `until`) is compared with the other time's own calendar date.
"""
import json
import re
import sqlite3
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, NotRequired, TypedDict, get_args

from agents.wip.revenue.data import NOW

Scope = Literal['mine', 'team', 'company']
Kind = Literal['call', 'email', 'meeting', 'chat', 'activity', 'document']
KINDS: tuple[str, ...] = get_args(Kind)
ITEM_KINDS = tuple(kind for kind in KINDS if kind != 'activity')  # activities log emails and meetings a second time
MAX_LIMIT = 200
MAX_TURNS = 60  # call turns per read_item
TITLE_CHARS = 100  # a chat message has no title; its header shows this much of the text
SNIPPET_TOKENS, SNIPPET_CHARS = 48, 300
JSON_COLUMNS = frozenset({'fields', 'recorder', 'to_ids', 'cc_ids', 'attendee_emails', 'attendee_ids', 'declined_ids',
                          'invitee_ids', 'invitee_responses', 'old_value', 'new_value', 'account_ids'})
EMAIL_NOISE = ('thread_id', 'headers', 'quoted_blocks')  # headers repeat in_reply_to; quoted_blocks are offsets


@dataclass(frozen=True)
class Ctx:
    db: sqlite3.Connection
    user_id: str
    now: str = NOW


class Page(TypedDict):
    rows: list[dict[str, Any]]
    truncated: bool
    names: NotRequired[dict[str, str]]


class NotFound(ValueError):
    """No record with that id, or none visible at `ctx.now`."""


def _compare(column: str, op: str, param: str) -> str:
    """SQL comparing a stored time with a time parameter as instants; a stored bare date uses the parameter's date."""
    return (f'(CASE WHEN length({column}) = 10 THEN {column} {op} substr(:{param}, 1, 10) '
            f'ELSE julianday({column}) {op} julianday(:{param}) END)')


def _visible(column: str) -> str:
    return _compare(column, '<=', 'now')


def _available(column: str) -> str:
    """Calendar entries, contacts and contact roles show unless they become available after now."""
    return f'({column} IS NULL OR {_visible(column)})'


MINE_SQL = {
    'owner': 'SELECT id FROM accounts WHERE owner_id = :user',
    'account_team': ("SELECT account_id FROM account_team WHERE user_id = :user "
                     f"AND (since IS NULL OR since = '' OR {_visible('since')}) "
                     f"AND (until IS NULL OR until = '' OR NOT {_visible('until')})"),
    'reports': 'SELECT a.id FROM accounts a JOIN users u ON u.id = a.owner_id WHERE u.manager_id = :user',
    'sourced': 'SELECT account_id FROM opportunities WHERE sourced_by_id = :user',
}
TEAM_SQL = 'SELECT a.id FROM accounts a JOIN users u ON u.id = a.owner_id WHERE u.team_id = :team'

ITEM_SQL: dict[str, str] = {
    'call': f"""SELECT c.id, 'call' AS kind, c.recorded_at AS at, m.title,
                       (SELECT COUNT(*) FROM call_turns t WHERE t.call_id = c.id) AS turns, c.duration_ms
                FROM item_accounts ia JOIN calls c ON c.id = ia.item_id LEFT JOIN calendar m ON m.id = c.meeting_id
                WHERE ia.account_id = :account AND {_visible('c.recorded_at')}""",
    'email': f"""SELECT e.id, 'email' AS kind, e.sent_at AS at, e.subject AS title, NULL AS turns, NULL AS duration_ms
                 FROM item_accounts ia JOIN emails e ON e.id = ia.item_id
                 WHERE ia.account_id = :account AND {_visible('e.sent_at')}""",
    'meeting': f"""SELECT m.id, 'meeting' AS kind, m.start AS at, m.title, NULL AS turns, NULL AS duration_ms
                   FROM item_accounts ia JOIN calendar m ON m.id = ia.item_id
                   WHERE ia.account_id = :account AND {_available('m.available_at')}""",
    'chat': f"""SELECT h.id, 'chat' AS kind, h.sent_at AS at, substr(h.text, 1, {TITLE_CHARS}) AS title, NULL AS turns,
                       NULL AS duration_ms
                FROM item_accounts ia JOIN chat h ON h.id = ia.item_id
                WHERE ia.account_id = :account AND {_visible('h.sent_at')}""",
    'activity': f"""SELECT a.id, 'activity' AS kind, a.occurred_at AS at,
                           'logged ' || a.kind || coalesce(' ' || json_extract(a.fields, '$.source_item_id'), '')
                               AS title,
                           NULL AS turns, NULL AS duration_ms
                    FROM activities a WHERE a.account_id = :account AND {_visible('a.occurred_at')}""",
    'document': f"""SELECT d.id, 'document' AS kind, d.filed_at AS at, d.title, NULL AS turns, NULL AS duration_ms
                    FROM item_accounts ia JOIN documents d ON d.id = ia.item_id
                    WHERE ia.account_id = :account AND {_visible('d.filed_at')}""",
}

ROW_ITEMS: dict[str, tuple[str, str]] = {  # id prefix -> (table, visibility); calls and emails have their own readers
    'mtg_': ('calendar', _available('available_at')),
    'cht_': ('chat', _visible('sent_at')),
    'doc_': ('documents', _visible('filed_at')),
    'act_': ('activities', _visible('occurred_at')),
}


def asker(ctx: Ctx) -> dict[str, Any]:
    """The asking user: id, name, title, role (the role's title), scope_rule ('none' without a roles row) and team
    (the team's label), each present only when set."""
    return _found(ctx, _fetch(ctx, """
        SELECT u.id, u.name, u.title, coalesce(json_extract(r.fields, '$.title'), u.role) AS role,
               coalesce(json_extract(r.fields, '$.scope_rule'), 'none') AS scope_rule,
               json_extract(t.fields, '$.label') AS team
        FROM users u LEFT JOIN roles r ON json_extract(r.fields, '$.code') = u.role
             LEFT JOIN teams t ON t.id = u.team_id
        WHERE u.id = :user""", user=ctx.user_id), ctx.user_id)


def accounts_in_scope(ctx: Ctx, scope: Scope) -> frozenset[str] | None:
    """The accounts `scope` covers for the asking user; None means every account. A role with no roles row is `none`."""
    if scope == 'company':
        return None
    user = ctx.db.execute("""SELECT u.team_id, json_extract(r.fields, '$.scope_rule') FROM users u
                             LEFT JOIN roles r ON json_extract(r.fields, '$.code') = u.role WHERE u.id = :user""",
                          {'user': ctx.user_id}).fetchone()
    if user is None:
        raise NotFound(f'no user {ctx.user_id!r}')
    team_id, rule = user[0], user[1] or 'none'
    if scope == 'team' and rule != 'reports':
        sql = TEAM_SQL
    elif scope not in ('mine', 'team'):
        raise ValueError(f'scope must be mine, team or company, got {scope!r}')
    elif rule in ('all', 'none'):
        return None if rule == 'all' else frozenset()
    elif rule in MINE_SQL:
        sql = MINE_SQL[rule]
    else:
        raise ValueError(f'user {ctx.user_id!r} has an unknown scope rule {rule!r}')
    return frozenset(row[0] for row in ctx.db.execute(sql, {'user': ctx.user_id, 'team': team_id, 'now': ctx.now}))


def list_accounts(ctx: Ctx, scope: Scope = 'mine', name_contains: str | None = None, type: str | None = None,
                  limit: int = 50) -> Page:
    """Account headers in `scope`, by name; `name_contains` and `type` ignore case."""
    _check_limit(limit)
    accounts = accounts_in_scope(ctx, scope)
    rows = _fetch(ctx, """SELECT id, name, type, industry, arr, owner_id, customer_since, duplicate_of FROM accounts
                          WHERE (:every OR id IN (SELECT value FROM json_each(:ids)))
                            AND (:name IS NULL OR instr(lower(name), lower(:name)) > 0)
                            AND (:type IS NULL OR lower(type) = lower(:type))
                          ORDER BY name, id LIMIT :limit""",
                  every=accounts is None, ids=json.dumps(sorted(accounts or ())), name=name_contains, type=type,
                  limit=limit + 1)
    return _named(ctx, _page(rows, limit))


def get_account(ctx: Ctx, account_id: str) -> dict[str, Any]:
    """One account with its owner, its current account team, its contacts and its opportunities, each opportunity
    with its contact roles."""
    account = _found(ctx, _fetch(ctx, 'SELECT * FROM accounts WHERE id = :id', id=account_id), account_id)
    owner = _fetch(ctx, 'SELECT id, name, title FROM users WHERE id = :id', id=account.get('owner_id'))
    team = _fetch(ctx, f"""SELECT DISTINCT u.id, u.name, u.title, t.role
                           FROM account_team t JOIN users u ON u.id = t.user_id
                           WHERE t.account_id = :id AND (t.since IS NULL OR t.since = '' OR {_visible('t.since')})
                             AND (t.until IS NULL OR t.until = '' OR NOT {_visible('t.until')})
                           ORDER BY t.role, u.name, u.id""", id=account_id)
    contacts = _fetch(ctx, f"""SELECT * FROM contacts WHERE account_id = :id AND {_available('available_at')}
                               ORDER BY name, id""", id=account_id)
    opportunities = _fetch(ctx, 'SELECT * FROM opportunities WHERE account_id = :id ORDER BY is_closed, close_date, id',
                           id=account_id)
    roles = _fetch(ctx, f"""SELECT cr.* FROM contact_roles cr JOIN opportunities o ON o.id = cr.opportunity_id
                            WHERE o.account_id = :id AND {_available('cr.available_at')} ORDER BY cr.id""",
                   id=account_id)
    return _named(ctx, {'account': account, **({'owner': owner[0]} if owner else {}), 'team': team,
                        'contacts': [_without(contact, 'account_id') for contact in contacts],
                        'opportunities': [_compact({**_without(deal, 'account_id'),
                                                    'contact_roles': [_without(role, 'opportunity_id') for role in roles
                                                                      if role['opportunity_id'] == deal['id']]})
                                          for deal in opportunities]})


def get_field_history(ctx: Ctx, record_id: str, limit: int = 100) -> Page:
    """Changes to one CRM record, oldest first, with old and new values decoded."""
    _check_limit(limit)
    rows = _fetch(ctx, f"""SELECT id, changed_at, field, old_value, new_value FROM field_history
                           WHERE record_id = :id AND {_visible('changed_at')}
                           ORDER BY julianday(changed_at), id LIMIT :limit""", id=record_id, limit=limit + 1)
    return _page(rows, limit)


def list_items(ctx: Ctx, account_id: str, kinds: Sequence[Kind] | None = None, since: str | None = None,
               limit: int = 50) -> Page:
    """Headers of the account's items, newest first: id, kind, at, title, and for a call its turns and duration.
    Every kind but activity unless `kinds` says otherwise."""
    _check_limit(limit)
    wanted = _kinds(kinds or ITEM_KINDS)
    _found(ctx, _fetch(ctx, 'SELECT id FROM accounts WHERE id = :id', id=account_id), account_id)
    union = ' UNION ALL '.join(ITEM_SQL[kind] for kind in wanted)
    rows = _fetch(ctx, f"""SELECT * FROM ({union}) WHERE :since IS NULL OR {_compare('at', '>=', 'since')}
                           ORDER BY julianday(at) DESC, id LIMIT :limit""",
                  account=account_id, since=_since(ctx, since), limit=limit + 1)
    return _page(rows, limit)


def read_item(ctx: Ctx, item_id: str, from_turn: int = 0, to_turn: int | None = None) -> dict[str, Any]:
    """One item in full: a span of at most 60 call turns, a whole email thread, or a meeting, chat message, document
    or activity. The table comes from the id prefix."""
    prefix = item_id[:item_id.find('_') + 1]
    if prefix == 'call_':
        return _named(ctx, _read_call(ctx, item_id, from_turn, to_turn))
    if prefix == 'msg_':
        return _named(ctx, _read_thread(ctx, item_id))
    if prefix not in ROW_ITEMS:
        raise NotFound(f'no item {item_id!r}: item ids start with call_, msg_, {", ".join(ROW_ITEMS)}')
    table, visible = ROW_ITEMS[prefix]
    return _named(ctx, _found(ctx, _fetch(ctx, f'SELECT * FROM {table} WHERE id = :id AND {visible}', id=item_id),
                              item_id))


def search(ctx: Ctx, need: str, account_id: str | None = None, kinds: Sequence[Kind] | None = None,
           limit: int = 10) -> Page:
    """Full-text hits over calls (by 20-turn part), emails, chat and documents, best first. Any word in `need`
    matches; FTS syntax in `need` is treated as plain words."""
    _check_limit(limit)
    wanted = _kinds(kinds)
    words = re.findall(r'[^\W_]+', need)
    if not words:
        return {'rows': [], 'truncated': False}
    rows = _fetch(ctx, f"""
        SELECT item_id AS id, kind, part, at,
               (SELECT json_group_array(account_id) FROM item_accounts ia
                WHERE ia.item_id = search_index.item_id) AS account_ids,
               snippet(search_index, 4, '', '', '…', {SNIPPET_TOKENS}) AS snippet
        FROM search_index
        WHERE search_index MATCH :query AND kind IN (SELECT value FROM json_each(:kinds))
          AND (:account IS NULL OR item_id IN (SELECT item_id FROM item_accounts WHERE account_id = :account))
          AND {_visible('at')}
        ORDER BY bm25(search_index), item_id, part LIMIT :limit""",
                  query=' OR '.join(f'"{word}"' for word in words), kinds=json.dumps(wanted), account=account_id,
                  limit=limit + 1)
    return _page([{**row, 'snippet': row['snippet'][:SNIPPET_CHARS]} if 'snippet' in row else row for row in rows],
                 limit)


def _read_call(ctx: Ctx, call_id: str, from_turn: int, to_turn: int | None) -> dict[str, Any]:
    call = _found(ctx, _fetch(ctx, f"""
        SELECT c.id, c.recorded_at, c.duration_ms, c.meeting_id, m.title,
               (SELECT COUNT(*) FROM call_turns t WHERE t.call_id = c.id) AS total_turns
        FROM calls c LEFT JOIN calendar m ON m.id = c.meeting_id
        WHERE c.id = :id AND {_visible('c.recorded_at')}""", id=call_id), call_id)
    total = call['total_turns']
    if from_turn < 0 or from_turn >= total or (to_turn is not None and to_turn < from_turn):
        raise ValueError(f'{call_id} has turns 0 to {total - 1}; got from_turn {from_turn}, to_turn {to_turn}')
    last = total - 1 if to_turn is None else min(to_turn, total - 1)
    end = min(last, from_turn + MAX_TURNS - 1)
    speakers = _fetch(ctx, """SELECT speaker_id AS id, speaker_label AS name, internal FROM call_turns
                              WHERE call_id = :id GROUP BY speaker_id ORDER BY min(idx)""", id=call_id)
    turns = _fetch(ctx, """SELECT idx, speaker_label AS speaker, text FROM call_turns
                           WHERE call_id = :id AND idx BETWEEN :start AND :end ORDER BY idx""",
                   id=call_id, start=from_turn, end=end)
    return {**call, 'from_turn': from_turn, 'to_turn': end, 'truncated': end < last, 'speakers': speakers,
            'turns': turns}


def _read_thread(ctx: Ctx, email_id: str) -> dict[str, Any]:
    visible = _visible('sent_at')
    email = _found(ctx, _fetch(ctx, f'SELECT thread_id FROM emails WHERE id = :id AND {visible}', id=email_id),
                   email_id)
    thread_id = email.get('thread_id')
    emails = _fetch(ctx, f"""SELECT * FROM emails WHERE (thread_id = :thread OR id = :id) AND {visible}
                             ORDER BY julianday(sent_at), id""", thread=thread_id, id=email_id)
    return _compact({'id': email_id, 'thread_id': thread_id,
                     'emails': [_without(message, *EMAIL_NOISE) for message in emails]})


def ids_in(value: Any, key: str = '') -> Iterator[tuple[str, str]]:
    """(key, id) for every string under an `id` or `*_id` key, or in a list under an `*_ids` key, anywhere in
    `value`."""
    if isinstance(value, dict):
        for name, item in value.items():
            yield from ids_in(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from ids_in(item, key if key.endswith('_ids') else '')
    elif isinstance(value, str) and (key == 'id' or key.endswith(('_id', '_ids'))):
        yield key, value


def _named[T: dict[str, Any]](ctx: Ctx, result: T) -> T:
    """`result` plus `names` for the users and contacts it refers to by id but does not itself list."""
    pairs = list(ids_in(result))
    listed = {value for key, value in pairs if key == 'id'}
    wanted = sorted({value for key, value in pairs if key != 'id'} - listed)
    found = dict(ctx.db.execute("""SELECT id, name FROM users WHERE id IN (SELECT value FROM json_each(:ids))
                                   UNION ALL
                                   SELECT id, name FROM contacts WHERE id IN (SELECT value FROM json_each(:ids))""",
                                {'ids': json.dumps(wanted)}).fetchall()) if wanted else {}
    names = {person: found[person] for person in wanted if found.get(person)}
    return {**result, 'names': names} if names else result  # type: ignore[return-value]


def _fetch(ctx: Ctx, sql: str, **params: Any) -> list[dict[str, Any]]:
    """Rows as new dicts, JSON-text columns decoded and empty values dropped, whatever the row factory."""
    cursor = ctx.db.execute(sql, {'now': ctx.now, **params})
    names = [column[0] for column in cursor.description]
    return [_compact({name: json.loads(value) if name in JSON_COLUMNS and isinstance(value, str) else value
                      for name, value in zip(names, row)}) for row in cursor]


def _compact(value: Any) -> Any:
    """A copy of `value` with None, '', [] and {} left out of every dict inside it."""
    if isinstance(value, dict):
        kept = {key: _compact(item) for key, item in value.items()}
        return {key: item for key, item in kept.items() if item is not None and item not in ('', [], {})}
    if isinstance(value, list):
        return [_compact(item) for item in value]
    return value


def _found(ctx: Ctx, rows: list[dict[str, Any]], record_id: str) -> dict[str, Any]:
    if not rows:
        raise NotFound(f'{record_id!r} not found: unknown id, or dated after now ({ctx.now})')
    return rows[0]


def _without(row: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key not in keys}


def _page(rows: list[dict[str, Any]], limit: int) -> Page:
    """`rows` was fetched with `limit + 1`, so an extra row means the result was cut."""
    return {'rows': rows[:limit], 'truncated': len(rows) > limit}


def _check_limit(limit: int) -> None:
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f'limit must be from 1 to {MAX_LIMIT}, got {limit}')


def _kinds(kinds: Sequence[str] | None) -> list[str]:
    if not kinds:
        return list(KINDS)
    unknown = sorted(set(kinds) - set(KINDS))
    if unknown:
        raise ValueError(f'unknown kind {", ".join(unknown)}; kinds are {", ".join(KINDS)}')
    return list(dict.fromkeys(kinds))


def _since(ctx: Ctx, since: str | None) -> str | None:
    """`since` as an ISO time in now's offset; a bare date or a time without an offset is read in it."""
    if since is None:
        return None
    try:
        moment = datetime.fromisoformat(since)
    except ValueError as error:
        raise ValueError(f'since must be an ISO date or time such as 2026-09-01, got {since!r}') from error
    zone = datetime.fromisoformat(ctx.now).tzinfo
    # In now's offset, as SQLite cannot read every offset Python can (one with seconds, say).
    return (moment.astimezone(zone) if moment.tzinfo else moment.replace(tzinfo=zone)).isoformat()
