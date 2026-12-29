"""Links (step 6): the browser's insert, Refresh's claim, the snapshot's file-storage check and title, old passages
searchable until a Refresh commits, the extraction chain, snapshots, and the indexing job end to end (fakes for the
network, the browser and embeddings)."""

import asyncio
import shutil
import uuid

import psycopg
import pytest

from agents.tutor import indexing, links
from agents.tutor import store as stores
from agents.tutor.agent_token import agent_token
from agents.tutor.tests.conftest import JWT_SECRET, project, user
from agents.tutor.tests.test_projects import as_user
from agents.tutor.tests.test_security import refused, two  # noqa: F401 (two is a fixture)
from agents.tutor.tests.test_server import rest_url, wait_for_functions  # noqa: F401 (rest_url is a fixture)
from agents.tutor.tests.test_shell import premium
from agents.tutor.tests.test_uploads import MiB, add_pdf, chunk_versions, fake_embed, fill, row, source_row

ARTICLE = " ".join(["Write-back caches acknowledge a write before it reaches the backing store."] * 6)
HTML = (f"<html><head><title>Caching [Guide]</title></head><body><nav>Home</nav><article><h1>Caching [Guide]</h1>"
        f"<p>{ARTICLE}</p><h2>Eviction</h2><p>{ARTICLE.replace('Write-back', 'LRU eviction')}</p></article>"
        f"</body></html>")
THIN = "<html><head><title>App</title></head><body><div id=root></div><script src=app.js></script></body></html>"


def add_link(conn, uid, pid, url="https://example.com/post", name=None, size=0) -> tuple:
    """The browser's insert, as the signed-in user: (id, name, origin, status, byte_size)."""
    with conn.transaction():
        as_user(conn, uid)
        return conn.execute("INSERT INTO sources (project_id, name, kind, origin, byte_size) "
                            "VALUES (%s, %s, 'web', %s, %s) RETURNING id, name, origin, status, byte_size",
                            (pid, name or url.removeprefix("https://"), url, size)).fetchone()


def pending_link(conn, url="https://example.com/post"):
    uid, pid = user(conn), project(conn)
    return uid, pid, add_link(conn, uid, pid, url)[0]


# --- the browser's insert (§3.4, §4.5) ---


def test_insert_keeps_the_url_and_declares_no_file(conn):
    uid, pid = user(conn), project(conn)
    sid, name, origin, status, size = add_link(conn, uid, pid, " https://example.com/a?b=1#c ", "example.com/a",
                                               size=10 * MiB)
    assert (name, origin, status, size) == ("example.com/a", "https://example.com/a?b=1#c", "pending", 0)


@pytest.mark.parametrize("url", ["http://example.com/", "https://", "https://user:pw@example.com/", "ftp://x.org",
                                 "https://exa mple.com/", "javascript:alert(1)", "https://example.com/" + "a" * 2048])
def test_insert_refuses_anything_but_an_https_link(conn, url):
    uid, pid = user(conn), project(conn)
    with pytest.raises(psycopg.errors.CheckViolation, match="Only https:// links"):
        add_link(conn, uid, pid, url, "x")


def test_links_count_toward_the_pending_cap_and_need_knowledge_base_space(conn):
    uid, pid = user(conn), project(conn)
    for i in range(10):
        add_link(conn, uid, pid, f"https://example.com/{i}")
    with pytest.raises(psycopg.errors.RaiseException, match="10 files still uploading"):
        add_link(conn, uid, pid, "https://example.com/11")
    other = project(conn, "Full", "b@test")
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, db_bytes) "
                 "VALUES (%s, 'big.pdf', 'pdf', 'x', 'ready', %s)", (other, 25 * MiB))
    with pytest.raises(psycopg.errors.RaiseException, match="Not enough space left"):
        add_link(conn, user(conn, "b@test"), other)


def test_insert_only_into_own_project(conn):
    user(conn, "a@test")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        add_link(conn, user(conn, "b@test"), project(conn, "A's", "a@test"))


# --- Refresh, the snapshot's size and title, searchable during Refresh (§5.4, §5.5) ---


def commit(st, sid, uid, chapter: str, size: int = 100, title: str = "Page title") -> None:
    lease = st.claim_source(sid, uid, None)["lease"]
    assert st.record_snapshot(sid, lease, size, title)
    st.stage_source_chunks(sid, lease, [row(0, chapter)])
    st.commit_source_index(sid, lease, {"parse_mode": "web"})


def test_first_index_names_the_link_after_its_title_and_refresh_keeps_the_name(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    taken = add_link(conn, uid, pid, "https://example.com/other", "Page title")[0]
    commit(st, sid, uid, "One", size=1234)
    r = conn.execute("SELECT name, byte_size, status FROM sources WHERE id = %s", (sid,)).fetchone()
    assert r == ("Page title (2)", 1234, "ready")
    conn.execute("UPDATE sources SET name = 'My notes' WHERE id = %s", (sid,))
    commit(st, sid, uid, "Two", size=99, title="New title")
    assert conn.execute("SELECT name, byte_size FROM sources WHERE id = %s", (sid,)).fetchone() == ("My notes", 99)
    assert taken


def test_a_ready_link_can_be_refreshed_but_a_ready_pdf_cannot(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    commit(st, sid, uid, "One")
    claim = st.claim_source(sid, uid, None)
    assert claim["claimed"] and claim["kind"] == "web"
    assert st.claim_source(sid, uid, None) == {"claimed": False}  # held by the Refresh
    pdf = add_pdf(conn, uid, pid)[0]
    lease = st.claim_source(pdf, uid, 10)["lease"]
    st.stage_source_chunks(pdf, lease, [row(0)])
    st.commit_source_index(pdf, lease, {})
    assert st.claim_source(pdf, uid, 10) == {"claimed": False}


def test_old_passages_stay_searchable_until_the_refresh_commits(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    assert st.catalog(pid).sources == {}  # never indexed: nothing searchable while it indexes
    commit(st, sid, uid, "Old")
    lease = st.claim_source(sid, uid, None)["lease"]
    st.stage_source_chunks(sid, lease, [row(0, "New")])
    assert st.catalog(pid).chapters() == ["Old"]  # refreshing: the committed version, never the staged one
    assert [h.section_path for h in st.search(pid, "text", [0.1] * 1536)] == ["Old"]
    assert st.section_ref(pid, "Page title", "Old") is not None
    st.fail_source(sid, lease, "http_503")  # a failed Refresh keeps the last copy searchable
    assert source_row(conn, sid)["status"] == "failed" and st.catalog(pid).chapters() == ["Old"]
    commit(st, sid, uid, "New")
    assert st.catalog(pid).chapters() == ["New"] and chunk_versions(conn, sid) == {3: 1}


def test_a_snapshot_that_does_not_fit_file_storage_fails_no_storage(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, byte_size) "
                 "VALUES (%s, 'old.pdf', 'pdf', 'x', 'ready', %s)", (pid, 25 * MiB - 50))
    lease = st.claim_source(sid, uid, None)["lease"]
    assert not st.record_snapshot(sid, lease, 100, "Title")
    r = source_row(conn, sid)
    assert (r["status"], r["meta"]["error"], r["byte_size"]) == ("failed", "no_storage", 0)
    with pytest.raises(psycopg.errors.RaiseException, match="no longer holds"):
        st.record_snapshot(sid, lease, 10, "Title")  # the lease is gone


def test_a_premium_snapshot_is_kept_past_the_free_space(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    premium(conn, uid)
    fill(conn, pid)
    lease = st.claim_source(sid, uid, None)["lease"]
    assert st.record_snapshot(sid, lease, 100, "Title")
    assert source_row(conn, sid)["byte_size"] == 100


# --- extraction (§5.3) ---


def test_a_plain_article_is_read_by_trafilatura():
    e = links.extract("https://example.com/post", "text/html", HTML)
    assert e.mode == "web" and e.title == "Caching Guide"
    assert "acknowledge a write before it reaches" in e.text and "LRU eviction" in e.text and "Home" not in e.text


@pytest.mark.parametrize("html", [THIN, "", "<html><body><p>Sign in to read.</p></body></html>"])
def test_a_page_with_no_readable_article_needs_login(html):
    """Script-built pages, logins and cookie walls: no browser in the sandbox any more (§5.3)."""
    with pytest.raises(links.LinkFailed) as e:
        links.extract("https://example.com/app", "text/html", html)
    assert e.value.code == "needs_login"


def test_plain_text_is_its_own_text():
    e = links.extract("https://example.com/notes.txt", "text/plain", f"  {ARTICLE}\n")
    assert (e.mode, e.title, e.text) == ("web", "example.com", ARTICLE)
    with pytest.raises(links.LinkFailed):
        links.extract("https://example.com/notes.txt", "text/plain", "short")


def test_read_page_snapshots_under_the_pages_own_url():
    e, md = links.read_page("https://example.com/final", "text/html", HTML)
    assert e.title == "Caching Guide" and "url: https://example.com/final\n" in md


def test_snapshot_round_trips_into_study_nodes_with_citable_paths():
    e = links.Extracted("web", "Caching Guide", "Intro text.\n\n## Eviction\n\nLRU text.")
    md = links.snapshot(e, "https://example.com/a (b)?q=1")
    assert md.startswith("---\ntitle: Caching Guide\nurl: https://example.com/a%20%28b%29?q=1\ncaptured_at: ")
    nodes = links.snapshot_nodes(md)
    assert [n.path for n in nodes] == ["Caching Guide", "Caching Guide › Eviction"]
    assert {n.url for n in nodes} == {"https://example.com/a%20%28b%29"}
    assert all(n.chapter == "Caching Guide" for n in nodes)


def test_titles_are_one_line_without_brackets():
    assert links.clean_title("  A [b]\n `c` ", "https://x.org/") == "A b c"
    assert links.clean_title("", "https://docs.x.org/p") == "docs.x.org"
    assert len(links.clean_title("t" * 500, "https://x.org/")) == 200


# --- the job end to end (local store; the Edge Function's page, fake upload and embeddings) ---


def link_source(sid, html=HTML, url="https://example.com/post", error=None) -> indexing.LinkSource:
    page = None if error else {"url": url, "content_type": "text/html", "text": html}
    return indexing.LinkSource(id=sid, kind="web", origin=url, put_url="https://storage.test/upload/sign?token=t",
                               page=page, error=error)


def uploads():
    sent = {}

    async def put(url, data):
        sent[url] = data
    return sent, put


def test_index_one_makes_a_link_ready_with_its_snapshot(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    sent, put = uploads()
    out = asyncio.run(indexing.index_one(st, uid, link_source(sid), fake_embed, put=put))
    assert out == {"project_id": str(pid), "busy": 0}
    (data,) = sent.values()
    r = source_row(conn, sid)
    assert r["status"] == "ready" and r["meta"]["parse_mode"] == "web" and r["byte_size"] == len(data)
    assert data.decode().startswith("---\ntitle: Caching Guide\nurl: https://example.com/post\n")
    assert st.catalog(pid).sources == {"Caching Guide": sid}
    hit = st.search(pid, "write-back caches", [0.001] * 1536)[0]
    assert (hit.source, hit.url) == ("Caching Guide", "https://example.com/post")


@pytest.mark.parametrize("code", ["blocked_address", "http_403", "page_too_big", "timeout", "unreachable"])
def test_a_link_the_edge_function_could_not_fetch_fails_with_its_reason(conn, code):
    st = stores.local(conn)
    uid, _, sid = pending_link(conn)
    sent, put = uploads()
    assert asyncio.run(indexing.index_one(st, uid, link_source(sid, error=code), fake_embed, put=put)) is None
    assert source_row(conn, sid)["meta"] == {"error": code} and sent == {}


def test_index_one_fails_a_thin_page_as_needs_login_and_uploads_nothing(conn):
    st = stores.local(conn)
    uid, _, sid = pending_link(conn)
    sent, put = uploads()
    assert asyncio.run(indexing.index_one(st, uid, link_source(sid, THIN), fake_embed, put=put)) is None
    assert source_row(conn, sid)["meta"] == {"error": "needs_login"} and sent == {}


def test_a_failed_upload_fails_the_refresh_and_keeps_the_last_copy(conn):
    st = stores.local(conn)
    uid, pid, sid = pending_link(conn)
    sent, put = uploads()
    asyncio.run(indexing.index_one(st, uid, link_source(sid), fake_embed, put=put))

    async def broken(url, data):
        raise OSError("storage down")
    assert asyncio.run(indexing.index_one(st, uid, link_source(sid), fake_embed, put=broken)) is None
    r = source_row(conn, sid)
    assert (r["status"], r["meta"]["error"], r["version"]) == ("failed", "failed", 2)
    assert st.catalog(pid).sources == {"Caching Guide": sid}


def test_index_in_accepts_links_and_rejects_bad_ones():
    uid, sid = uuid.uuid4(), uuid.uuid4()
    page = {"url": "https://example.com/x", "content_type": "text/html", "text": "<p>x</p>"}
    web = {"id": sid, "kind": "web", "origin": "https://example.com/", "put_url": "https://s.test/u", "page": page}
    body = indexing.IndexIn.model_validate({"user_id": uid, "sources": [
        web, {**web, "page": None, "error": "http_404"},
        {"id": sid, "kind": "pdf", "get_url": "https://s.test/g", "byte_size": 1}]})
    assert [type(s) for s in body.sources] == [indexing.LinkSource, indexing.LinkSource, indexing.IndexSource]
    for bad in ({"origin": "http://example.com/"}, {"origin": "https://x/" + "a" * 2048}, {"put_url": "file:///x"},
                {"page": None}, {"error": "timeout"}, {"page": None, "error": "Not A Code"},
                {"page": {**page, "content_type": "application/pdf"}}, {"page": {**page, "url": "http://x/"}},
                {"page": {**page, "text": "x" * (indexing.PAGE_MAX_CHARS + 1)}}):
        with pytest.raises(ValueError):
            indexing.IndexIn.model_validate({"user_id": uid, "sources": [{**web, **bad}]})


# --- both transports: the link job over Supabase's REST API as tutor_agent ---


def test_the_link_job_over_rest(conn, rest_url, monkeypatch):  # noqa: F811
    token = agent_token(JWT_SECRET)
    wait_for_functions(conn, rest_url, token)
    monkeypatch.setattr(stores, "REST_PATH", "")
    st = stores.rest(rest_url, "anon-key", token)
    uid, pid, sid = pending_link(conn)
    sent, put = uploads()
    assert asyncio.run(indexing.index_one(st, uid, link_source(sid), fake_embed, put=put)) == {
        "project_id": str(pid), "busy": 0}
    r = source_row(conn, sid)
    assert r["status"] == "ready" and r["byte_size"] == len(next(iter(sent.values())))
    lease = st.claim_source(sid, uid, None)["lease"]  # Refresh
    assert not st.record_snapshot(sid, lease, 26 * MiB, "Too big")
    assert source_row(conn, sid)["meta"]["error"] == "no_storage"
    st.close()


# --- two users through the browser's REST API (§4.5) ---


def link(c, pid, url="https://example.com/post", **extra):
    return c.post("/sources", params={"select": "id,name,origin,status,byte_size"},
                  json={"project_id": str(pid), "name": "example.com/post", "kind": "web", "origin": url,
                        "byte_size": 0, **extra})


def test_links_only_into_own_projects_and_only_https(two, conn):  # noqa: F811
    ca, cb, pa, pb = two["ca"], two["cb"], two["pa"], two["pb"]
    assert refused(link(cb, pa))  # a's project
    r = link(cb, pb)
    assert r.status_code == 201 and r.json()[0]["origin"] == "https://example.com/post"
    for extra in ({"status": "ready"}, {"meta": {"indexed_at": "2026-01-01"}}, {"version": 2}):
        assert refused(link(cb, pb, **extra)), extra  # server-only columns
    bad = link(cb, pb, "http://169.254.169.254/latest/meta-data/")
    assert bad.status_code == 400 and "Only https://" in bad.json()["message"]
    on = {"id": f"eq.{r.json()[0]['id']}", "select": "id"}
    assert ca.patch("/sources", params=on, json={"name": "mine"}).json() == []  # b's link: a can't rename or delete
    assert ca.delete("/sources", params=on).json() == []
    assert refused(cb.patch("/sources", params=on, json={"origin": "https://other.example/"}))  # no URL swap
    assert refused(cb.post("/rpc/record_snapshot", json={"source": r.json()[0]["id"], "lease": "now", "size": 1,
                                                          "page_title": "x"}))
    assert conn.execute("SELECT count(*) FROM sources WHERE project_id = %s", (pa,)).fetchone() == (0,)


# --- the link evals' scoring (link_evals.py) ---


def test_eval_coverage_ignores_markup_and_order():
    from agents.tutor.link_evals import coverage
    assert coverage("Caches trade freshness for speed.", "**Caches** trade _freshness_\nfor speed") == 1.0
    assert coverage("one two three four", "one two") == 0.5


@pytest.mark.skipif(not shutil.which("deno"), reason="needs deno")
def test_eval_ssrf_cases_are_refused_by_the_edge_fetch_offline():
    from agents.tutor.link_evals import run_ssrf
    rows = asyncio.run(run_ssrf([("https://127.0.0.1/", "loopback"), ("https://[::ffff:a9fe:a9fe]/", "mapped"),
                                 ("http://example.com/", "http")]))
    assert [(r["blocked"], r["reason"]) for r in rows] == [
        (True, "blocked_address"), (True, "blocked_address"), (True, "not_https")]


def test_link_passages_cite_as_chips():
    # the web UI renders a [label](url) link as a citation chip only when the label contains " › " (answer.ts)
    from agents.tutor.agent import _format
    from agents.tutor.evals import citations
    md = links.snapshot(links.Extracted("web", "Caching Guide", "Intro.\n\n## Eviction\n\nLRU."), "https://x.org/a (1)")
    nodes = links.snapshot_nodes(md)
    hits = [stores.Hit(n.path, n.section_path, None, None, n.text, "Caching Guide", n.url) for n in nodes]
    formatted = [_format(h).split("\n")[0] for h in hits]
    assert formatted == ["[Caching Guide › Caching Guide](https://x.org/a%20%281%29)",
                         "[Caching Guide › Eviction](https://x.org/a%20%281%29)"]
    assert citations(" ".join(formatted)) == ["Caching Guide", "Eviction"]
