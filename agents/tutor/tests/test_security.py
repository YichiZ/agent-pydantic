"""Two users through the REST API the browser uses (PostgREST, role authenticated, each with their own JWT): neither
can read, change or delete the other's rows, see templates, or run anything but the browser's functions (§4.5)."""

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


def test_no_browser_access_to_chunks_or_activity(two):
    for table in ("chunks", "activity_log"):
        assert refused(two["cb"].get(f"/{table}")), table


SOURCE_COLUMNS = ("id,project_id,name,kind,origin,status,byte_size,db_bytes,hidden_at,meta,template_source_id,"
                  "created_at")


def test_sources_read_only_own_and_only_the_listed_columns(two, conn):
    ca, cb, pa = two["ca"], two["cb"], two["pa"]
    sa = conn.execute("INSERT INTO sources (project_id, name, kind, origin) VALUES (%s, 'A doc', 'pdf', 'a.pdf') "
                      "RETURNING id", (pa,)).fetchone()[0]
    assert cb.post("/rpc/ensure_starter_projects", json={}).status_code in (200, 204)
    rows = cb.get("/sources", params={"select": SOURCE_COLUMNS}).json()
    assert sorted(r["name"] for r in rows) == ["Introduction", "RAG"]  # b's starter copies; not a's, no templates
    assert {r["meta"]["passages"] for r in rows} == {2} and all(r["template_source_id"] for r in rows)
    assert [r["name"] for r in ca.get("/sources", params={"select": "name"}).json()] == ["A doc"]
    assert refused(cb.get("/sources", params={"select": "id,version"}))  # server-only columns stay hidden
    # starter rows are never renamed, deleted or unhidden from the browser (step 5's writes are for own rows only)
    mine = rows[0]["id"]
    sel = {"id": f"eq.{mine}", "select": "id"}
    assert cb.patch("/sources", params=sel, json={"name": "renamed"}).json() == []
    assert refused(cb.patch("/sources", params=sel, json={"hidden_at": None}))
    assert cb.delete("/sources", params=sel).json() == []
    assert conn.execute("SELECT count(*), min(name) FROM sources WHERE id IN (%s, %s)", (mine, sa)).fetchone() == (
        2, "A doc")


def test_hide_and_restore_only_own_starter_rows(two, conn):
    ca, cb = two["ca"], two["cb"]
    for c in (ca, cb):
        assert c.post("/rpc/ensure_starter_projects", json={}).status_code in (200, 204)
    a_row, a_project = conn.execute(
        "SELECT s.id, s.project_id FROM sources s JOIN projects p ON p.id = s.project_id "
        "WHERE p.user_id = %s AND s.template_source_id IS NOT NULL LIMIT 1", (two["a"],)).fetchone()
    assert refused(cb.post("/rpc/hide_source", json={"source": str(a_row)}))
    assert ca.post("/rpc/hide_source", json={"source": str(a_row)}).status_code in (200, 204)
    assert cb.post("/rpc/restore_starter_sources", json={"project": str(a_project)}).json() == 0
    assert conn.execute("SELECT hidden_at IS NOT NULL FROM sources WHERE id = %s", (a_row,)).fetchone() == (True,)
    assert ca.post("/rpc/restore_starter_sources", json={"project": str(a_project)}).json() == 1
    plain = conn.execute("INSERT INTO sources (project_id, name, kind, origin) VALUES (%s, 'Mine', 'pdf', 'm.pdf') "
                         "RETURNING id", (two["pa"],)).fetchone()[0]
    assert ca.post("/rpc/hide_source", json={"source": str(plain)}).status_code >= 400  # only starter rows hide


def test_start_from_template_for_the_caller_only(two, conn):
    cb = two["cb"]
    pid = cb.post("/rpc/start_from_template", json={"slug": ASD}).json()
    assert conn.execute("SELECT user_id FROM projects WHERE id = %s", (pid,)).fetchone() == (two["b"],)
    assert cb.post("/rpc/start_from_template", json={"slug": ASD}).json() == pid
    assert cb.post("/rpc/start_from_template", json={"slug": "ai-engineering"}).status_code >= 400  # not legacy
    assert refused(cb.post("/rpc/start_from_template", json={"slug": ASD, "uid": str(two["a"])}))
    assert conn.execute("SELECT count(*) FROM projects WHERE user_id = %s", (two["a"],)).fetchone() == (1,)


def test_my_usage_is_the_callers(two, conn):
    conn.execute("INSERT INTO activity_log (user_id, kind, counted) VALUES (%s, 'turn', true)", (two["a"],))
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, byte_size, db_bytes) "
                 "VALUES (%s, 'A doc', 'pdf', 'a.pdf', 10, 20)", (two["pa"],))
    a, b = (two[c].post("/rpc/my_usage", json={}).json() for c in ("ca", "cb"))
    assert (a["messages"]["used"], a["kb_bytes"]["used"], a["file_bytes"]["used"]) == (1, 20, 10)
    assert (b["messages"]["used"], b["kb_bytes"]["used"], b["file_bytes"]["used"]) == (0, 0, 0)
    assert refused(two["cb"].post("/rpc/my_usage", json={"uid": str(two["a"])}))


def test_learn_sessions_only_on_own_sources_and_listed_only_to_the_owner(two, conn):
    ca, cb = two["ca"], two["cb"]
    for c in (ca, cb):
        assert c.post("/rpc/ensure_starter_projects", json={}).status_code in (200, 204)
    a_lesson, a_project = conn.execute(
        "SELECT s.id, s.project_id FROM sources s JOIN projects p ON p.id = s.project_id "
        "WHERE p.user_id = %s AND s.kind = 'web' ORDER BY s.name LIMIT 1", (two["a"],)).fetchone()
    assert refused(cb.post("/rpc/start_learn_session", json={"source": str(a_lesson), "chapter": None,
                                                              "goal_level": 4}))
    assert cb.post("/rpc/learn_chapters", json={"project": str(a_project)}).json() == []
    chat = ca.post("/rpc/start_learn_session", json={"source": str(a_lesson), "chapter": None, "goal_level": 4}).json()
    rows = ca.post("/rpc/learn_chapters", json={"project": str(a_project)}).json()
    assert [r["session"]["chat_id"] for r in rows if r["session"]] == [chat]
    # b can't read, rename, delete or take over a's Learn chat; a can't write its levels from the browser
    assert cb.get("/chats", params={"id": f"eq.{chat}"}).json() == []
    assert cb.delete("/chats", params={"id": f"eq.{chat}"}).json() == []
    assert refused(ca.patch("/chats", params={"id": f"eq.{chat}"}, json={"learn": {"phase": "mastered"}}))
    assert refused(ca.post("/rpc/start_learn_session", json={"source": str(a_lesson), "uid": str(two["b"])}))
    assert conn.execute("SELECT learn->>'phase' FROM chats WHERE id = %s", (chat,)).fetchone() == ("diagnostic",)


@pytest.mark.parametrize("fn,args", [("hide_source", {"source": str(uuid.uuid4())}),
                                     ("start_learn_session", {"source": str(uuid.uuid4())}),
                                     ("learn_chapters", {"project": str(uuid.uuid4())}),
                                     ("restore_starter_sources", {"project": str(uuid.uuid4())}),
                                     ("start_from_template", {"slug": ASD}), ("my_usage", {}),
                                     ("delete_my_account", {})])
def test_anon_cannot_run_the_browser_functions(two, fn, args):
    anon = httpx.post(f"{two['cb'].base_url}/rpc/{fn}", json=args, headers={"Content-Profile": "tutor"})
    assert refused(anon)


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


def test_delete_my_account_asks_for_the_callers_deletion_only(two, conn):
    ca, cb = two["ca"], two["cb"]
    assert refused(cb.post("/rpc/delete_my_account", json={"uid": str(two["a"])}))  # takes no user argument
    assert cb.post("/rpc/delete_my_account", json={}).status_code in (200, 204)
    assert conn.execute("SELECT user_id FROM activity_log WHERE kind = 'delete_request'").fetchall() == [(two["b"],)]
    # only a request: the clean-up job deletes; b's rows stay until then, a's are untouched
    for uid in (two["a"], two["b"]):
        assert conn.execute("SELECT count(*) FROM projects WHERE user_id = %s", (uid,)).fetchone() == (1,)
    assert ca.get("/chats").json()[0]["title"] == "secret"
    assert refused(cb.get("/activity_log"))



# --- Step 5: uploads (own PDF rows, create_project, Storage paths) ---

UPLOAD = "id,name,origin,status"


def upload(c: httpx.Client, pid, name="paper.pdf", size=1000, **extra) -> httpx.Response:
    return c.post("/sources", params={"select": UPLOAD},
                  json={"project_id": str(pid), "name": name, "kind": "pdf", "origin": "x", "byte_size": size, **extra})


def test_sources_insert_only_into_own_projects_with_the_path_set_by_the_server(two, conn):
    ca, cb, a, pa, pb = two["ca"], two["cb"], two["a"], two["pa"], two["pb"]
    assert refused(upload(cb, pa))  # a's project
    r = upload(cb, pb, origin=f"{a}/stolen.pdf")
    assert r.status_code == 201
    row = r.json()[0]
    assert (row["origin"], row["status"]) == (f"{two['b']}/{row['id']}.pdf", "pending")
    for extra in ({"status": "ready"}, {"db_bytes": 0}, {"template_source_id": row["id"]}, {"meta": {}},
                  {"job_started_at": None}, {"version": 2}):
        assert refused(upload(cb, pb, "y.pdf", **extra)), extra  # server-only columns
    assert conn.execute("SELECT count(*) FROM sources WHERE project_id = %s", (pa,)).fetchone() == (0,)
    over = upload(cb, pb, "huge.pdf", size=26 * 1024 * 1024)
    assert over.status_code == 400 and "over 25 MB" in over.json()["message"]
    assert len(upload(ca, pa).json()) == 1


def test_sources_rename_and_delete_only_own_rows(two, conn):
    ca, cb, pa, pb = two["ca"], two["cb"], two["pa"], two["pb"]
    sa = upload(ca, pa).json()[0]["id"]
    sb_ = upload(cb, pb).json()[0]["id"]
    on = lambda sid: {"id": f"eq.{sid}", "select": "id,name"}  # noqa: E731
    assert cb.patch("/sources", params=on(sa), json={"name": "mine"}).json() == []
    assert cb.delete("/sources", params=on(sa)).json() == []
    assert refused(cb.patch("/sources", params=on(sb_), json={"status": "ready"}))
    assert refused(cb.patch("/sources", params=on(sb_), json={"project_id": str(pa)}))
    assert cb.patch("/sources", params=on(sb_), json={"name": " Better.pdf "}).json()[0]["name"] == "Better.pdf"
    assert len(cb.delete("/sources", params=on(sb_)).json()) == 1
    assert conn.execute("SELECT name FROM sources WHERE id = %s", (sa,)).fetchone() == ("paper.pdf",)


def test_create_project_for_the_caller_only(two, conn):
    cb = two["cb"]
    pid = cb.post("/rpc/create_project", json={"project_name": "Mine"}).json()["id"]
    assert conn.execute("SELECT user_id FROM projects WHERE id = %s", (pid,)).fetchone() == (two["b"],)
    assert refused(cb.post("/rpc/create_project", json={"project_name": "x", "uid": str(two["a"])}))
    anon = httpx.post(f"{cb.base_url}/rpc/create_project", json={"project_name": "x"},
                      headers={"Content-Profile": "tutor"})
    assert refused(anon)
    assert conn.execute("SELECT count(*) FROM projects WHERE user_id = %s", (two["a"],)).fetchone() == (1,)


# Storage paths: the Storage API runs the policies as role authenticated with the user's JWT claims, so they are
# checked in SQL the same way (test_uploads.py: upload, read, update and delete, both users).
from agents.tutor.tests.test_uploads import (  # noqa: E402
    storage,
    test_read_and_delete_only_own_folder,
    test_upload_only_to_own_pending_pdf_path,
)

__all__ = ["storage", "test_read_and_delete_only_own_folder", "test_upload_only_to_own_pending_pdf_path"]
