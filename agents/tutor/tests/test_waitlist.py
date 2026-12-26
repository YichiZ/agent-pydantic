"""The waitlist: a signed-out visitor can add an email and learn nothing else; opening the app takes it off."""

import httpx
import psycopg
import pytest

from agents.tutor import cli, db
from agents.tutor.agent_token import agent_token
from agents.tutor.tests.conftest import JWT_SECRET, user
from agents.tutor.tests.test_projects import templates
from agents.tutor.tests.test_security import refused, user_token
from agents.tutor.tests.test_server import rest_url, wait_for_functions  # noqa: F401 (rest_url is a fixture)


def emails(conn) -> list[str]:
    return [r[0] for r in db.waiting(conn)]


def test_a_signed_out_visitor_can_join_and_nothing_more(conn, request):
    url = request.getfixturevalue("rest_url")
    wait_for_functions(conn, url, agent_token(JWT_SECRET))
    with httpx.Client(base_url=url, headers={"Accept-Profile": "tutor", "Content-Profile": "tutor"}) as anon:
        first = anon.post("/rpc/join_waitlist", json={"address": " New@Example.com "})
        again = anon.post("/rpc/join_waitlist", json={"address": "new@example.com"})
        assert first.status_code == again.status_code == 204 and first.content == again.content == b""
        assert emails(conn) == ["new@example.com"]
        for table in ("waitlist", "projects", "sources", "chats", "chat_messages", "attempts", "activity_log"):
            assert refused(anon.get(f"/{table}")), table
        assert refused(anon.post("/waitlist", json={"email": "x@example.com"}))
        assert refused(anon.delete("/waitlist", params={"email": "eq.new@example.com"}))


@pytest.mark.parametrize("bad", [None, "", "nope", "a@b", "a b@c.co", "a@b@c.co", "a@b.co\nc@d.co", "a" * 250 + "@b.co"])
def test_refuses_what_is_not_one_email(conn, bad):
    with pytest.raises(psycopg.errors.RaiseException, match="valid email"):
        conn.execute("SELECT tutor.join_waitlist(%s)", (bad,))
    assert emails(conn) == []


def test_stops_at_the_cap(conn):
    conn.execute("INSERT INTO waitlist SELECT i || '@x.co' FROM generate_series(1, 10000) i")
    with pytest.raises(psycopg.errors.RaiseException, match="full"):
        conn.execute("SELECT tutor.join_waitlist('late@x.co')")


def test_opening_the_app_takes_only_that_person_off(conn, request, monkeypatch, capsys):
    url = request.getfixturevalue("rest_url")
    templates(conn)
    for e in ("in@test.co", "out@test.co"):
        conn.execute("SELECT tutor.join_waitlist(%s)", (e,))
    uid = user(conn, "In@test.co")  # invited
    monkeypatch.setattr(cli, "_connect", lambda: conn)
    assert cli.main(["waitlist"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("  in@test.co  (invited)") and lines[1].endswith("  out@test.co")
    wait_for_functions(conn, url, agent_token(JWT_SECRET))
    r = httpx.post(f"{url}/rpc/ensure_starter_projects", json={},
                   headers={"Authorization": f"Bearer {user_token(uid)}", "Content-Profile": "tutor"})
    assert r.status_code == 204 and emails(conn) == ["out@test.co"]
