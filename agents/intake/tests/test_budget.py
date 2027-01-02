"""The day's money: when a visitor is told that it is used up, and when only that the page is busy."""

import pytest

from agents.intake.chat import CHAT_RESERVE_USD
from agents.intake.hosted import store
from agents.intake.hosted.activities import RUN_RESERVE_USD
from agents.intake.tests.test_store import accepted, count, in_parallel, new_run


def spend(conn, visitor: str, usd: float, settled: bool = True) -> int:
    """Money of today that others have used, in amounts no visitor's own limit refuses."""
    return conn.execute("""INSERT INTO intake_public.usage (day, visitor, kind, reserved_usd, actual_usd)
        VALUES ((now() AT TIME ZONE 'utc')::date, %s, 'run', %s, %s) RETURNING id""",
                        (visitor, usd, usd if settled else None)).fetchone()[0]


def age(conn, minutes: int) -> None:
    conn.execute('UPDATE intake_public.usage SET created_at = now() - make_interval(mins => %s)', (minutes,))


@pytest.mark.parametrize(('spender', 'usd', 'used', 'busy'), [
    ('bob', store.DAILY_USD, "Today's budget for this page is used up", 'The page is busy'),
    ('ann', store.VISITOR_USD, 'your share', 'You have too much in progress')])
def test_busy_is_not_used_up(public_database, spender, usd, used, busy):
    spent = spend(public_database, spender, usd, settled=False)
    with pytest.raises(store.Busy, match=f'^{busy}.*in a minute'):
        store.reserve(public_database, 'ann', 'chat', 0.01)
    new_run(public_database)  # it reserves later, when there may be room again

    age(public_database, 6)  # nothing runs that long: the request failed, and may have been billed
    for refused in (lambda: store.reserve(public_database, 'ann', 'chat', 0.01), lambda: new_run(public_database)):
        with pytest.raises(store.LimitReached, match=f'{used}.*midnight') as e:
            refused()
        assert not isinstance(e.value, store.Busy)

    age(public_database, 0)
    store.settle(public_database, spent, usd)  # really spent
    with pytest.raises(store.LimitReached, match=used):
        store.reserve(public_database, 'ann', 'chat', 0.01)
    assert count(public_database, 'jobs') == 1


def test_used_up_is_said_before_busy(public_database):
    spend(public_database, 'bob', store.DAILY_USD - store.VISITOR_USD, settled=False)
    spend(public_database, 'ann', store.VISITOR_USD)
    with pytest.raises(store.LimitReached, match='your share'):
        store.reserve(public_database, 'ann', 'chat', 0.01)


def test_one_visitor_cannot_use_up_everyones_money(public_database):
    assert RUN_RESERVE_USD + CHAT_RESERVE_USD <= store.VISITOR_USD
    results = in_parallel(15, lambda conn: store.reserve(conn, 'ann', 'chat', CHAT_RESERVE_USD))
    assert len(accepted(results)) == int(store.VISITOR_USD / CHAT_RESERVE_USD) == 4
    store.reserve(public_database, 'bob', 'run', RUN_RESERVE_USD)


def test_a_run_that_was_refused_or_never_started_is_not_counted(public_database):
    for message in (*store.BUSY, store.NOT_STARTED, 'The fax could not be read.'):
        for _ in range(2):
            store.fail(public_database, new_run(public_database), message)
    for _ in range(store.RUNS_PER_DAY - 2):
        new_run(public_database)
    with pytest.raises(store.LimitReached, match=f'{store.RUNS_PER_DAY} runs'):
        new_run(public_database)
