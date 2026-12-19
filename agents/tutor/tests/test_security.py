"""Two users through the REST API the browser uses (PostgREST, role authenticated, each with their own JWT): neither
can read, change or delete the other's rows, see templates, or run anything but ensure_starter_projects (§4.5)."""

import base64
import hashlib
import hmac
import json
import time
import uuid

import httpx
import pytest

from agents.tutor.agent_token import agent_token
from agents.tutor.tests.conftest import JWT_SECRET, project, user
from agents.tutor.tests.test_db import FUNCTIONS, INTERNAL_FUNCTIONS
from agents.tutor.tests.test_projects import ASD, templates
from agents.tutor.tests.test_server import rest_url, wait_for_functions  # noqa: F401 (rest_url is a fixture)


def _b64(data: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).rstrip(b"=").decode()


def user_token(uid: uuid.UUID) -> str:
    """A signed-in user's JWT, as Supabase Auth issues it (HS256, role authenticated, sub = the user)."""
    claims = {"role": "authenticated", "sub": str(uid), "exp": int(time.time()) + 600}
    head = f"{_b64({'alg': 'HS256', 'typ': 'JWT'})}.{_b64(claims)}"
    sig = hmac.new(JWT_SECRET.encode(), head.encode(), hashlib.sha256).digest()
    return f"{head}.{base64.urlsafe_b64encode(sig).rstrip(b'=').decode()}"


@pytest.fixture
def two(conn, request):
    """Users a and b, each signed in, each with a project and a chat; and both starter templates."""
    url = request.getfixturevalue("rest_url")
    templates(conn)
    a, b = user(conn, "a@test"), user(conn, "b@test")
    pa, pb = project(conn, "A's", "a@test"), project(conn, "B's", "b@test")
    chat_a = conn.execute("INSERT INTO chats (user_id, project_id, title) VALUES (%s, %s, 'secret') RETURNING id",
                          (a, pa)).fetchone()[0]
    wait_for_functions(conn, url, agent_token(JWT_SECRET))

    def client(uid):
        return httpx.Client(base_url=url, headers={
            "Authorization": f"Bearer {user_token(uid)}", "Accept-Profile": "tutor", "Content-Profile": "tutor",
            "Prefer": "return=representation"})

    with client(a) as ca, client(b) as cb:
        yield {"a": a, "b": b, "pa": pa, "pb": pb, "chat_a": chat_a, "ca": ca, "cb": cb}


def refused(r: httpx.Response) -> bool:
    return r.status_code in (401, 403, 404)


def test_projects_own_rows_only(two, conn):
    cb, pa, pb = two["cb"], two["pa"], two["pb"]
    assert [p["id"] for p in cb.get("/projects", params={"select": "id"}).json()] == [str(pb)]
    assert cb.get("/projects", params={"id": f"eq.{pa}"}).json() == []
    assert cb.get("/projects", params={"template_slug": "not.is.null"}).json() == []  # templates never show
    # update and delete someone else's: no rows match
    assert cb.patch("/projects", params={"id": f"eq.{pa}"}, json={"name": "mine now"}).json() == []
    assert cb.delete("/projects", params={"id": f"eq.{pa}"}).json() == []
    assert conn.execute("SELECT name FROM projects WHERE id = %s", (pa,)).fetchone() == ("A's",)
    # own: rename and delete are allowed; nothing but the name can change, and no one inserts
    assert cb.patch("/projects", params={"id": f"eq.{pb}"}, json={"name": "Renamed"}).json()[0]["name"] == "Renamed"
    assert refused(cb.patch("/projects", params={"id": f"eq.{pb}"}, json={"user_id": str(two["a"])}))
    assert refused(cb.patch("/projects", params={"id": f"eq.{pb}"}, json={"template_slug": ASD}))
    assert refused(cb.post("/projects", json={"name": "Free", "user_id": str(two["b"])}))
    assert len(cb.delete("/projects", params={"id": f"eq.{pb}"}).json()) == 1


def test_chats_own_rows_in_own_projects(two, conn):
    cb, pa, pb, chat_a = two["cb"], two["pa"], two["pb"], two["chat_a"]
    assert cb.get("/chats").json() == []
    assert cb.get("/chat_messages").json() == []
    assert cb.patch("/chats", params={"id": f"eq.{chat_a}"}, json={"title": "x"}).json() == []
    assert cb.delete("/chats", params={"id": f"eq.{chat_a}"}).json() == []
    assert conn.execute("SELECT title FROM chats WHERE id = %s", (chat_a,)).fetchone() == ("secret",)
    b = str(two["b"])
    assert refused(cb.post("/chats", json={"user_id": b, "project_id": str(pa), "title": "t"}))  # a's project
    assert refused(cb.post("/chats", json={"user_id": str(two["a"]), "project_id": str(pb), "title": "t"}))
    template = conn.execute("SELECT id FROM projects WHERE template_slug = %s", (ASD,)).fetchone()[0]
    assert refused(cb.post("/chats", json={"user_id": b, "project_id": str(template), "title": "t"}))
    lesson = conn.execute("SELECT id FROM sources LIMIT 1").fetchone()[0]
    assert refused(cb.post("/chats", json={"user_id": b, "project_id": str(pb), "title": "t", "kind": "learn",
                                           "learn_source_id": str(lesson)}))  # Learn chats are the server's
    r = cb.post("/chats", json={"user_id": b, "project_id": str(pb), "title": "t", "history": []})  # as the web app
    assert r.status_code == 201 and r.json()[0]["kind"] == "chat"


def test_no_browser_access_to_sources_chunks_or_activity(two):
    for table in ("sources", "chunks", "activity_log"):
        assert refused(two["cb"].get(f"/{table}")), table


@pytest.mark.parametrize("fn", sorted(FUNCTIONS + INTERNAL_FUNCTIONS))
def test_browser_cannot_run_internal_or_agent_functions(two, fn, conn):
    args = {"uid": str(two["a"]), "slug": ASD} if fn == "copy_template" else {}
    assert refused(two["cb"].post(f"/rpc/{fn}", json=args))
    assert conn.execute("SELECT count(*) FROM projects WHERE user_id = %s", (two["a"],)).fetchone() == (1,)


def test_ensure_starter_projects_seeds_the_caller_only(two, conn):
    cb = two["cb"]
    assert cb.post("/rpc/ensure_starter_projects", json={}).status_code in (200, 204)
    assert sorted(p["name"] for p in cb.get("/projects").json()) == ["Agentic system design", "B's"]
    assert cb.post("/rpc/ensure_starter_projects", json={}).status_code in (200, 204)  # no second copy
    assert len(cb.get("/projects").json()) == 2
    assert conn.execute("SELECT count(*) FROM projects WHERE user_id = %s", (two["a"],)).fetchone() == (1,)
    assert refused(cb.post("/rpc/ensure_starter_projects", json={"uid": str(two["a"])}))  # takes no user argument
    anon = httpx.post(f"{cb.base_url}/rpc/ensure_starter_projects", json={}, headers={"Content-Profile": "tutor"})
    assert refused(anon)
