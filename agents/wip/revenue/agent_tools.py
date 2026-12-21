"""The six queries as the model's tools, with the same names and arguments.

Each wrapper passes the run's `Ctx` (the world, the asking user and the clock) from `Deps`, so no tool takes a user
or a time and the model cannot choose who it acts for. A refused query (an unknown id, a bad argument) comes back to
the model as a retry carrying the reason. Results go to the model whole.

The wrappers are async so they run on the event loop's thread: Pydantic AI runs a sync tool in a worker thread, and
a `sqlite3` connection refuses use from a thread other than its own.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic_ai import ModelRetry, RunContext, Tool

from agents.wip.revenue import queries
from agents.wip.revenue.queries import Ctx, Kind, Page, Scope


@dataclass(frozen=True)
class Deps:
    ctx: Ctx


def _call[R](ctx: RunContext[Deps], query: Callable[..., R], **arguments: Any) -> R:
    try:
        return query(ctx.deps.ctx, **arguments)
    except ValueError as error:  # NotFound is a ValueError too
        raise ModelRetry(str(error)) from error


async def list_accounts(ctx: RunContext[Deps], scope: Scope = 'mine', name_contains: str | None = None,
                        type: str | None = None, limit: int = 50) -> Page:
    """List account headers by name: id, name, type, industry, arr, owner_id. Use it to find accounts and their ids.

    Args:
        scope: 'mine', 'team' or 'company'; the instructions say what mine and team mean for this user.
        name_contains: Part of the account name, any case.
        type: The account type, any case, such as Customer or Prospect.
        limit: At most this many rows, 1 to 200; `truncated` is true when more exist.
    """
    return _call(ctx, queries.list_accounts, scope=scope, name_contains=name_contains, type=type, limit=limit)


async def get_account(ctx: RunContext[Deps], account_id: str) -> dict[str, Any]:
    """Read one account's CRM record: its fields, owner, current account team, contacts, and opportunities with
    their contact roles. CRM fields can be stale or wrong; calls and emails record what was actually said.

    Args:
        account_id: The account's id.
    """
    return _call(ctx, queries.get_account, account_id=account_id)


async def get_field_history(ctx: RunContext[Deps], record_id: str, limit: int = 100) -> Page:
    """List the changes to one CRM record (an opportunity, account or contact), oldest first: when each field
    changed, from what and to what. Use it to see when a stage, amount or close date moved.

    Args:
        record_id: The record's id.
        limit: At most this many changes, 1 to 200; `truncated` is true when more exist.
    """
    return _call(ctx, queries.get_field_history, record_id=record_id, limit=limit)


async def list_items(ctx: RunContext[Deps], account_id: str, kinds: list[Kind] | None = None,
                     since: str | None = None, limit: int = 50) -> Page:
    """List the headers of an account's calls, emails, meetings, chat messages and documents, newest first: id,
    kind, at, title, and for a call its turns and duration. Activities, the CRM's logs of those same emails and
    meetings, come only when `kinds` asks for them. Read an item with read_item.

    Args:
        account_id: The account's id.
        kinds: Only these kinds: call, email, meeting, chat, activity, document.
        since: Only items at or after this ISO date or time, such as 2026-09-01.
        limit: At most this many rows, 1 to 200; `truncated` is true when more exist.
    """
    return _call(ctx, queries.list_items, account_id=account_id, kinds=kinds, since=since, limit=limit)


async def read_item(ctx: RunContext[Deps], item_id: str, from_turn: int = 0,
                    to_turn: int | None = None) -> dict[str, Any]:
    """Read one item by id: an email with its whole thread, a meeting, chat message, document or activity, or up to
    60 turns of a call transcript. A call says which turns it holds (from_turn, to_turn, total_turns) and whether
    more follow (truncated); read on by calling again with a later from_turn.

    Args:
        item_id: The item's id, from list_items or search.
        from_turn: For a call, the first turn to read, counting from 0.
        to_turn: For a call, the last turn to read; at most 60 turns come back.
    """
    return _call(ctx, queries.read_item, item_id=item_id, from_turn=from_turn, to_turn=to_turn)


async def search(ctx: RunContext[Deps], need: str, account_id: str | None = None, kinds: list[Kind] | None = None,
                 limit: int = 10) -> Page:
    """Full-text search over call transcripts (in parts of 20 turns), emails, chat messages and documents, best
    match first. Any of the words matches. Each hit has the item id, kind, part (a call's turns, such as 240-259),
    time, account ids and a snippet. Read a hit with read_item, for a call from the first turn of its part.

    Args:
        need: The words to look for.
        account_id: Only items tied to this account.
        kinds: Only these kinds: call, email, chat, document.
        limit: At most this many hits, 1 to 200; `truncated` is true when more exist.
    """
    return _call(ctx, queries.search, need=need, account_id=account_id, kinds=kinds, limit=limit)


TOOLS: tuple[Tool[Deps], ...] = tuple(Tool(wrapper) for wrapper in (list_accounts, get_account, get_field_history,
                                                                     list_items, read_item, search))
