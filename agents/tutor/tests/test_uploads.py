"""PDF uploads (step 5): the browser's insert (path, names, limits), stuck pending sources, create_project, the Storage
policies, the indexing job's lease and version swap, parsing in a subprocess, /index, and starter prompts."""

import asyncio
import io
import json
import time
import uuid
from pathlib import Path

import psycopg
import pypdf
import pytest
from fastapi.testclient import TestClient
from pydantic_ai import models
from pydantic_ai.models.test import TestModel

from agents.tutor import db, indexing, ingest
from agents.tutor import store as stores
from agents.tutor.agent_token import agent_token
from agents.tutor.ingest import OutlineEntry
from agents.tutor.server import app
from agents.tutor.tests.conftest import JWT_SECRET, TEST_URL, project, user
from agents.tutor.tests.test_projects import as_user, chunk, ensure, templates
from agents.tutor.tests.test_server import rest_url, wait_for_functions  # noqa: F401 (rest_url is a fixture)
from agents.tutor.tests.test_shell import call, premium

MiB = 1024 * 1024
SECRET = "s3cret"

# Supabase Storage's shapes, as production has them (production code never creates these), like conftest's auth stub.
STORAGE_STUB = """
CREATE SCHEMA IF NOT EXISTS storage;
CREATE TABLE IF NOT EXISTS storage.buckets (id text PRIMARY KEY, name text NOT NULL, public boolean DEFAULT false,
  file_size_limit bigint, allowed_mime_types text[]);
CREATE TABLE IF NOT EXISTS storage.objects (id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  bucket_id text REFERENCES storage.buckets, name text, owner uuid, metadata jsonb,
  created_at timestamptz DEFAULT now(), UNIQUE (bucket_id, name));
CREATE OR REPLACE FUNCTION storage.foldername(name text) RETURNS text[] LANGUAGE plpgsql AS $$
DECLARE _parts text[];
BEGIN
  SELECT string_to_array(name, '/') INTO _parts;
  RETURN _parts[1:array_length(_parts, 1) - 1];
END $$;
ALTER TABLE storage.objects ENABLE ROW LEVEL SECURITY;
GRANT USAGE ON SCHEMA storage TO anon, authenticated;
GRANT ALL ON storage.objects TO anon, authenticated;
GRANT SELECT ON storage.buckets TO anon, authenticated;
"""


@pytest.fixture
def storage(conn):
    """Supabase Storage (stubbed) with migrate's bucket and policies; dropped after, so other tests see none."""
    conn.execute(STORAGE_STUB)
    db.migrate(conn)
    yield
    conn.execute("DROP SCHEMA storage CASCADE")


# --- helpers ---


def add_pdf(conn, uid: uuid.UUID, pid: uuid.UUID, name: str = "paper.pdf", size: int = 1000,
            origin: str = "evil/elsewhere.pdf") -> tuple:
    """The browser's insert, as the signed-in user: (id, name, origin, status)."""
    with conn.transaction():
        as_user(conn, uid)
        return conn.execute("INSERT INTO sources (project_id, name, kind, origin, byte_size) "
                            "VALUES (%s, %s, 'pdf', %s, %s) RETURNING id, name, origin, status",
                            (pid, name, origin, size)).fetchone()


def make_pdf(pages: list[str], bookmarks: list[tuple[str, int]] = ()) -> bytes:
    """A real PDF: each page's lines in Helvetica; bookmarks as (title, 1-based page)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        lines = "".join(f"({line.replace(chr(92), '').replace('(', '').replace(')', '')}) Tj T* "
                        for line in text.splitlines())
        stream = f"BT /F1 11 Tf 14 TL 72 740 Td {lines}ET".encode("latin-1")
        objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + (body if isinstance(body, bytes) else body.encode()) + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    if not bookmarks:
        return bytes(out)
    writer = pypdf.PdfWriter(clone_from=pypdf.PdfReader(io.BytesIO(bytes(out))))
    for title, page in bookmarks:
        writer.add_outline_item(title=title, page_number=page - 1)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


WORDS = "Caches trade freshness for speed and every write policy decides who pays that cost later on".split()


def page_text(n: int, words: int = 350) -> str:
    """A page of invented prose, about `words` words, 12 per line."""
    body = [WORDS[(n + i) % len(WORDS)] for i in range(words)]
    return "\n".join(" ".join(body[i:i + 12]) for i in range(0, len(body), 12))


async def fake_embed(texts: list[str]) -> list[list[float]]:
    return [[0.001 * (i + 1)] * 1536 for i, _ in enumerate(texts)]


def source_row(conn, sid) -> dict:
    cur = conn.execute("SELECT status, version, byte_size, db_bytes, meta, job_started_at FROM sources WHERE id = %s",
                       (sid,))
    return dict(zip([c.name for c in cur.description], cur.fetchone()))


def chunk_versions(conn, sid) -> dict[int, int]:
    return dict(conn.execute("SELECT version, count(*)::int FROM chunks WHERE source_id = %s GROUP BY 1", (sid,)))


# --- the browser's insert (§4.5, §5.1) ---


def test_insert_sets_the_storage_path_and_ignores_the_browsers(conn):
    uid, pid = user(conn), project(conn)
    sid, name, origin, status = add_pdf(conn, uid, pid)
    assert (name, origin, status) == ("paper.pdf", f"{uid}/{sid}.pdf", "pending")


def test_duplicate_names_get_a_suffix(conn):
    uid, pid = user(conn), project(conn)
    names = [add_pdf(conn, uid, pid, n)[1] for n in ("paper.pdf", "Paper.pdf", "paper.pdf", "notes", "notes")]
    assert names == ["paper.pdf", "Paper (2).pdf", "paper (3).pdf", "notes", "notes (2)"]


@pytest.mark.parametrize("size,used,message", [
    (26 * MiB, 0, "This PDF is over 25 MB"),
    (6 * MiB, 20 * MiB, r"Not enough file storage left \(5.0 of 25 MB\)"),
])
def test_insert_refuses_a_file_that_does_not_fit(conn, size, used, message):
    uid, pid = user(conn), project(conn)
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, byte_size) "
                 "VALUES (%s, 'old.pdf', 'pdf', 'x', 'ready', %s)", (pid, used))
    with pytest.raises(psycopg.errors.RaiseException, match=message):
        add_pdf(conn, uid, pid, size=size)
    add_pdf(conn, uid, pid, size=25 * MiB - used)  # exactly what's left fits


def test_insert_refuses_when_the_knowledge_base_is_full(conn):
    uid, pid = user(conn), project(conn)
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, db_bytes) "
                 "VALUES (%s, 'big.pdf', 'pdf', 'x', 'ready', %s)", (pid, 25 * MiB))
    with pytest.raises(psycopg.errors.RaiseException, match=r"Not enough space left \(0.0 of 25 MB\)"):
        add_pdf(conn, uid, pid)


def fill(conn, pid: uuid.UUID) -> None:
    """An indexed source over the free plan's 25 MB of both files and knowledge base."""
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, byte_size, db_bytes) "
                 "VALUES (%s, 'full.pdf', 'pdf', 'x', 'ready', %s, %s)", (pid, 30 * MiB, 30 * MiB))


def test_premium_insert_has_no_space_limit_but_keeps_the_file_limit(conn):
    premium(conn, uid := user(conn))
    fill(conn, pid := project(conn))
    add_pdf(conn, uid, pid, size=25 * MiB)
    with pytest.raises(psycopg.errors.RaiseException, match="This PDF is over 25 MB"):
        add_pdf(conn, uid, pid, size=25 * MiB + 1)


def test_starter_content_takes_no_space(conn):
    templates(conn)
    ensure(conn, uid := user(conn))
    conn.execute("UPDATE sources SET byte_size = 30 * 1024 * 1024, db_bytes = 30 * 1024 * 1024 "
                 "WHERE template_source_id IS NOT NULL")
    add_pdf(conn, uid, project(conn))


def test_ten_pending_sources_at_most_and_stuck_ones_expire(conn):
    uid, pid = user(conn), project(conn)
    ids = [add_pdf(conn, uid, pid, f"{i}.pdf")[0] for i in range(10)]
    with pytest.raises(psycopg.errors.RaiseException, match="10 files still uploading"):
        add_pdf(conn, uid, pid, "eleventh.pdf")
    conn.execute("UPDATE sources SET created_at = now() - interval '31 minutes', "
                 "ingested_at = now() - interval '31 minutes' WHERE id = %s", (ids[0],))
    add_pdf(conn, uid, pid, "eleventh.pdf")
    assert source_row(conn, ids[0])["status"] == "failed"
    assert source_row(conn, ids[0])["meta"] == {"error": "stuck"} and source_row(conn, ids[0])["byte_size"] == 0


def test_insert_only_into_own_project_and_only_pending_sources(conn):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        add_pdf(conn, b, project(conn, "A's", "a@test"))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # status is the server's
        with conn.transaction():
            as_user(conn, a)
            conn.execute("INSERT INTO sources (project_id, name, kind, origin, status) "
                         "VALUES (%s, 'x', 'pdf', 'x', 'ready')", (project(conn, "A's", "a@test"),))


def test_uploads_pause_at_95_percent_of_storage(conn, storage):
    uid, pid = user(conn), project(conn)
    assert not conn.execute("SELECT tutor.capacity_paused()").fetchone()[0]
    conn.execute("INSERT INTO storage.objects (bucket_id, name, metadata) "
                 "VALUES ('kb-files', 'other/x.pdf', jsonb_build_object('size', (0.96 * 1024 * 1024 * 1024)::bigint))")
    assert conn.execute("SELECT tutor.capacity_paused()").fetchone()[0]
    with pytest.raises(psycopg.errors.RaiseException, match="Uploads are paused"):
        add_pdf(conn, uid, pid)


def test_premium_uploads_pause_at_capacity_too(conn):
    premium(conn, uid := user(conn))
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, byte_size) "
                 "VALUES (%s, 'x', 'pdf', 'x', 'ready', 0.96 * 1024 * 1024 * 1024)", (pid := project(conn),))
    with pytest.raises(psycopg.errors.RaiseException, match="Uploads are paused"):
        add_pdf(conn, uid, pid)


def test_declared_sizes_count_toward_capacity_without_storage(conn):
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, byte_size) "
                 "VALUES (%s, 'x', 'pdf', 'x', 0.96 * 1024 * 1024 * 1024)", (project(conn),))
    assert conn.execute("SELECT tutor.capacity_paused()").fetchone()[0]


def test_rename_trims_and_checks_and_never_touches_starter_rows(conn):
    templates(conn)
    ensure(conn, uid := user(conn))
    sid = add_pdf(conn, uid, project(conn))[0]
    with conn.transaction():
        as_user(conn, uid)
        assert conn.execute("UPDATE sources SET name = '  Better name.pdf ' WHERE id = %s RETURNING name",
                            (sid,)).fetchone() == ("Better name.pdf",)
        assert conn.execute("UPDATE sources SET name = 'x' WHERE template_source_id IS NOT NULL").rowcount == 0
        assert conn.execute("DELETE FROM sources WHERE template_source_id IS NOT NULL").rowcount == 0
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.transaction():
            as_user(conn, uid)
            conn.execute("UPDATE sources SET name = '   ' WHERE id = %s", (sid,))
    with pytest.raises(psycopg.errors.UniqueViolation):
        add2 = add_pdf(conn, uid, project(conn), "other.pdf")[0]
        with conn.transaction():
            as_user(conn, uid)
            conn.execute("UPDATE sources SET name = 'better NAME.pdf' WHERE id = %s", (add2,))


# --- create_project (§3.1 Flow C, §4.5.1) ---


def test_create_project_uses_the_monthly_allowance(conn):
    uid = user(conn)
    first = call(conn, uid, "SELECT tutor.create_project('  Physics ')")
    assert conn.execute("SELECT name, user_id FROM projects WHERE id = %s", (first["id"],)).fetchone() == (
        "Physics", uid)
    call(conn, uid, "SELECT tutor.create_project('Physics')")  # names may repeat
    over = call(conn, uid, "SELECT tutor.create_project('Third')")
    assert over["error"] == "limit" and (over["limit"], over["used"], over["max"]) == ("projects", 2, 2)
    assert set(over) == {"error", "limit", "used", "max", "resets_on"}
    assert call(conn, uid, "SELECT tutor.my_usage()")["projects"]["used"] == 2
    conn.execute("DELETE FROM projects WHERE user_id = %s", (uid,))  # deleting gives no slot back
    assert call(conn, uid, "SELECT tutor.create_project('Fourth')")["error"] == "limit"


def test_premium_creates_projects_without_a_monthly_limit(conn):
    free, paid = user(conn), user(conn, "b@test")
    conn.execute("UPDATE auth.users SET raw_app_meta_data = '{\"plan\": \"premium\"}' WHERE id = %s", (paid,))
    for uid in (free, paid):
        for name in ("One", "Two"):
            assert "id" in call(conn, uid, "SELECT tutor.create_project(%s)", (name,))
    assert call(conn, free, "SELECT tutor.create_project('Three')")["error"] == "limit"
    assert "id" in call(conn, paid, "SELECT tutor.create_project('Three')")
    assert call(conn, paid, "SELECT tutor.my_usage()")["projects"]["used"] == 3


@pytest.mark.parametrize("name", ["", "   ", "x" * 81])
def test_create_project_checks_the_name(conn, name):
    with pytest.raises(psycopg.errors.CheckViolation):
        call(conn, user(conn), "SELECT tutor.create_project(%s)", (name,))
    assert call(conn, user(conn), "SELECT tutor.my_usage()")["projects"]["used"] == 0


# --- Storage (§4.4), two users ---


def storage_as(conn, uid, sql: str, args=()) -> int:
    """A statement on storage.objects as the signed-in user, as the Storage API runs it; rows affected."""
    with conn.transaction():
        as_user(conn, uid)
        return conn.execute(sql, args).rowcount


def put(conn, uid, name: str, size: int = 1000) -> int:
    return storage_as(conn, uid, "INSERT INTO storage.objects (bucket_id, name, owner, metadata) "
                                 "VALUES ('kb-files', %s, %s, jsonb_build_object('size', %s))", (name, uid, size))


def test_bucket_is_private_with_the_limits(conn, storage):
    assert conn.execute("SELECT public, file_size_limit, allowed_mime_types FROM storage.buckets "
                        "WHERE id = 'kb-files'").fetchone() == (False, 25 * MiB, ["application/pdf", "text/markdown"])


def test_upload_only_to_own_pending_pdf_path(conn, storage):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    sid = add_pdf(conn, a, project(conn, "A's", "a@test"))[0]
    for who, name in [(b, f"{a}/{sid}.pdf"),  # someone else's source
                      (b, f"{b}/{sid}.pdf"),  # their own folder, but a's source
                      (a, f"{a}/{uuid.uuid4()}.pdf"),  # no such source
                      (a, f"{a}/{sid}.md"),  # not the PDF's path
                      (a, f"{a}/x/{sid}.pdf")]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            put(conn, who, name)
    assert put(conn, a, f"{a}/{sid}.pdf") == 1
    conn.execute("UPDATE sources SET status = 'ready' WHERE id = %s", (sid,))
    conn.execute("DELETE FROM storage.objects")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # only while pending
        put(conn, a, f"{a}/{sid}.pdf")


def test_read_and_delete_only_own_folder(conn, storage):
    a, b = user(conn, "a@test"), user(conn, "b@test")
    sid = add_pdf(conn, a, project(conn, "A's", "a@test"))[0]
    put(conn, a, f"{a}/{sid}.pdf")
    assert storage_as(conn, b, "SELECT FROM storage.objects") == 0
    assert storage_as(conn, b, "DELETE FROM storage.objects") == 0
    assert storage_as(conn, b, "UPDATE storage.objects SET name = %s", (f"{b}/{sid}.pdf",)) == 0
    assert storage_as(conn, a, "SELECT FROM storage.objects") == 1
    assert storage_as(conn, a, "UPDATE storage.objects SET name = 'x'") == 0  # no update policy: files never move
    assert storage_as(conn, a, "DELETE FROM storage.objects") == 1


def test_migrate_without_storage_is_fine(conn):
    db.migrate(conn)
    assert conn.execute("SELECT to_regclass('storage.objects')").fetchone() == (None,)


# --- the indexing job's RPCs (§5.4, §5.5) ---


def pending(conn, size: int = 1000) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    uid, pid = user(conn), project(conn)
    return uid, pid, add_pdf(conn, uid, pid, size=size)[0]


def row(i: int, chapter: str = "Ch") -> dict:
    return {"ord": i, "section_key": chapter, "url": None, "node_path": chapter, "section_path": chapter,
            "chapter": chapter, "page_start": 1, "page_end": 1, "text": f"text {i}", "embedding": json.dumps([0.1] * 1536)}


def test_claim_takes_the_real_size_and_leases(conn):
    st = stores.local(conn)
    uid, _, sid = pending(conn, size=10)
    assert st.claim_source(sid, user(conn, "b@test"), 1) is None  # someone else's
    claim = st.claim_source(sid, uid, 4000)
    assert claim["claimed"] and claim["kind"] == "pdf" and claim["name"] == "paper.pdf"
    r = source_row(conn, sid)
    assert (r["status"], r["byte_size"]) == ("indexing", 4000)
    assert st.claim_source(sid, uid, 4000) == {"claimed": False}  # held


def test_claim_fails_a_file_that_no_longer_fits(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn, size=10)
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, byte_size) "
                 "VALUES (%s, 'old.pdf', 'pdf', 'x', 'ready', %s)", (pid, 24 * MiB))
    assert st.claim_source(sid, uid, 2 * MiB) == {"claimed": False, "error": "no_storage"}
    r = source_row(conn, sid)
    assert (r["status"], r["meta"]["error"], r["byte_size"]) == ("failed", "no_storage", 2 * MiB)


def test_full_job_swaps_to_the_new_version(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    lease = st.claim_source(sid, uid, 1000)["lease"]
    assert st.reserve_source_bytes(sid, lease, 3 * 10240)
    assert source_row(conn, sid)["db_bytes"] == 3 * 10240
    assert st.stage_source_chunks(sid, lease, [row(0), row(1)]) == 2
    assert st.stage_source_chunks(sid, lease, [row(2)]) == 1
    assert st.catalog(pid).sources == {}  # nothing searchable before the commit
    out = st.commit_source_index(sid, lease, {"parse_mode": "pages"})
    assert out == {"project_id": str(pid), "busy": 0}
    r = source_row(conn, sid)
    assert (r["status"], r["version"], r["job_started_at"]) == ("ready", 2, None)
    assert r["meta"]["passages"] == 3 and r["meta"]["parse_mode"] == "pages" and "indexed_at" in r["meta"]
    assert 3 * 6000 < r["db_bytes"] < 3 * 10240  # exact: three 1536-dim vectors and their text
    assert chunk_versions(conn, sid) == {2: 3}
    assert st.catalog(pid).sources == {"paper.pdf": sid}


def test_commit_reports_other_sources_still_busy(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    add_pdf(conn, uid, pid, "second.pdf")
    lease = st.claim_source(sid, uid, 1000)["lease"]
    st.stage_source_chunks(sid, lease, [row(0)])
    assert st.commit_source_index(sid, lease, {})["busy"] == 1


def test_retry_replaces_the_old_version_atomically(conn):
    # a source with passages (version 1) that failed later: search keeps nothing of it while it re-indexes, and the
    # commit leaves only the new version
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    chunk(conn, sid, 0, "Old", "Old")
    conn.execute("UPDATE sources SET status = 'failed' WHERE id = %s", (sid,))
    lease = st.claim_source(sid, uid, 1000)["lease"]
    st.stage_source_chunks(sid, lease, [row(0, "New")])
    assert chunk_versions(conn, sid) == {1: 1, 2: 1}
    st.commit_source_index(sid, lease, {})
    assert chunk_versions(conn, sid) == {2: 1}
    assert st.catalog(pid).chapters() == ["New"]


def test_reserve_fails_too_big_before_embedding(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, db_bytes) "
                 "VALUES (%s, 'big.pdf', 'pdf', 'x', 'ready', %s)", (pid, 24 * MiB))
    lease = st.claim_source(sid, uid, 1000)["lease"]
    assert not st.reserve_source_bytes(sid, lease, 2 * MiB)
    r = source_row(conn, sid)
    assert (r["status"], r["meta"]["error"], r["db_bytes"]) == ("failed", "too_big", 0)


def test_premium_indexes_past_the_free_space(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    premium(conn, uid)
    fill(conn, pid)
    claim = st.claim_source(sid, uid, 2 * MiB)
    assert claim["claimed"]
    assert st.reserve_source_bytes(sid, claim["lease"], 2 * MiB)
    r = source_row(conn, sid)
    assert (r["status"], r["byte_size"], r["db_bytes"]) == ("indexing", 2 * MiB, 2 * MiB)


def test_a_stale_job_is_taken_over_and_can_no_longer_write(conn):
    st = stores.local(conn)
    uid, _, sid = pending(conn)
    old = st.claim_source(sid, uid, 1000)["lease"]
    st.stage_source_chunks(sid, old, [row(0), row(1)])
    assert st.claim_source(sid, uid, 1000) == {"claimed": False}  # not stale yet
    conn.execute("UPDATE sources SET job_started_at = job_started_at - interval '6 minutes' WHERE id = %s", (sid,))
    stale = source_row(conn, sid)["job_started_at"]
    new = st.claim_source(sid, uid, 1000)["lease"]
    assert chunk_versions(conn, sid) == {}  # the abandoned job's partial passages went
    for write in (lambda: st.stage_source_chunks(sid, old, [row(5)]), lambda: st.commit_source_index(sid, old, {}),
                  lambda: st.reserve_source_bytes(sid, old, 1),
                  lambda: st.stage_source_chunks(sid, stale.isoformat(), [row(5)])):
        with pytest.raises(psycopg.errors.RaiseException, match="no longer holds"):
            write()
    st.fail_source(sid, old, "failed")  # a lost job's failure changes nothing
    assert source_row(conn, sid)["status"] == "indexing"
    st.stage_source_chunks(sid, new, [row(0)])
    st.commit_source_index(sid, new, {})
    assert source_row(conn, sid)["status"] == "ready"


def test_fail_drops_staged_passages(conn):
    st = stores.local(conn)
    uid, _, sid = pending(conn)
    lease = st.claim_source(sid, uid, 1000)["lease"]
    st.stage_source_chunks(sid, lease, [row(0)])
    st.fail_source(sid, lease, "no_text")
    r = source_row(conn, sid)
    assert (r["status"], r["meta"], r["db_bytes"]) == ("failed", {"error": "no_text"}, 0)
    assert chunk_versions(conn, sid) == {}
    assert st.claim_source(sid, uid, 1000)["claimed"]  # Retry
    assert "error" not in source_row(conn, sid)["meta"]


def test_ready_sources_are_not_claimed_and_claims_expire_stuck_uploads(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    stuck = add_pdf(conn, uid, pid, "stuck.pdf")[0]
    conn.execute("UPDATE sources SET created_at = now() - interval '40 minutes', "
                 "ingested_at = now() - interval '40 minutes' WHERE id = %s", (stuck,))
    lease = st.claim_source(sid, uid, 1000)["lease"]
    assert source_row(conn, stuck)["status"] == "failed"
    st.stage_source_chunks(sid, lease, [row(0)])
    st.commit_source_index(sid, lease, {})
    assert st.claim_source(sid, uid, 1000) == {"claimed": False}


def test_set_starter_prompts_only_on_user_projects(conn):
    st = stores.local(conn)
    tpl = templates(conn)
    pid = project(conn)
    st.set_starter_prompts(pid, ["One?", "Two?"])
    st.set_starter_prompts(tpl["agentic-system-design"], ["Hijack?", "Two?"])
    assert conn.execute("SELECT starter_prompts FROM projects WHERE id = %s", (pid,)).fetchone() == (["One?", "Two?"],)
    assert "Hijack?" not in conn.execute("SELECT starter_prompts FROM projects WHERE id = %s",
                                         (tpl["agentic-system-design"],)).fetchone()[0]


def test_deleting_an_indexed_source_drops_the_prompts_made_from_it(conn):
    templates(conn)
    ensure(conn, uid := user(conn))

    def prompts(p):
        return conn.execute("SELECT starter_prompts FROM projects WHERE id = %s", (p,)).fetchone()[0]
    pid = project(conn)
    stores.local(conn).set_starter_prompts(pid, ["One?", "Two?"])
    never_indexed, indexed = add_pdf(conn, uid, pid)[0], add_pdf(conn, uid, pid, "b.pdf")[0]
    conn.execute("UPDATE sources SET status = 'ready' WHERE id = %s", (indexed,))
    for sid, left in ((never_indexed, ["One?", "Two?"]), (indexed, [])):  # the browser's delete, as the user
        with conn.transaction():
            as_user(conn, uid)
            assert conn.execute("DELETE FROM sources WHERE id = %s", (sid,)).rowcount == 1
        assert prompts(pid) == left
    # A starter project goes back to its template's prompts.
    (sp, tpl), = conn.execute("SELECT id, template_id FROM projects WHERE user_id = %s AND template_id IS NOT NULL "
                              "LIMIT 1", (uid,)).fetchall()
    own = add_pdf(conn, uid, sp)[0]
    conn.execute("UPDATE sources SET status = 'ready' WHERE id = %s", (own,))
    stores.local(conn).set_starter_prompts(sp, ["Mine?", "Too?"])
    with conn.transaction():
        as_user(conn, uid)
        conn.execute("DELETE FROM sources WHERE id = %s", (own,))
    assert prompts(sp) == prompts(tpl) != []
    with conn.transaction():
        as_user(conn, uid)
        conn.execute("DELETE FROM projects WHERE id = %s", (pid,))  # a cascade of sources is fine


# --- parsing (§5.2) ---


def test_pdf_nodes_prefers_bookmarks_then_headings_then_pages():
    pages = [f"Alpha\n{page_text(0, 30)}", f"Beta\n{page_text(1, 30)}"]
    mode, nodes = indexing.pdf_nodes(pages, [OutlineEntry("Alpha", 1, 0), OutlineEntry("Beta", 2, 0)])
    assert mode == "bookmarks" and [n.chapter for n in nodes] == ["Alpha", "Beta"]
    mode, nodes = indexing.pdf_nodes(["Preface words here.\n# One\nfirst body text", "more\n## Two\nsecond body"], [])
    assert mode == "headings"
    assert [(n.chapter, n.page_start, n.page_end) for n in nodes] == [("Introduction", 1, 1), ("One", 1, 2),
                                                                      ("Two", 2, 2)]
    mode, nodes = indexing.pdf_nodes([page_text(i, 20) for i in range(7)], [OutlineEntry("Gone", 99, 0)])
    assert mode == "pages" and [(n.section_path, n.page_start, n.page_end) for n in nodes] == [
        ("Pages 1–5", 1, 5), ("Pages 6–7", 6, 7)]


def test_pdf_nodes_fails_no_text():
    with pytest.raises(indexing.Failed, match="no_text"):
        indexing.pdf_nodes(["   ", "a few words only", ""], [])


def write(tmp_path: Path, data: bytes) -> Path:
    (path := tmp_path / "f.pdf").write_bytes(data)
    return path


def test_parse_reads_a_real_pdf_in_a_subprocess(tmp_path):
    data = make_pdf([f"Alpha\n{page_text(0, 40)}", f"Beta\n{page_text(1, 40)}"], [("Alpha", 1), ("Beta", 2)])
    pages, outline = asyncio.run(indexing.parse_pdf(write(tmp_path, data)))
    assert len(pages) == 2 and pages[0].startswith("Alpha") and "freshness" in pages[1]
    assert outline == [OutlineEntry("Alpha", 1, 0), OutlineEntry("Beta", 2, 0)]


@pytest.mark.parametrize("data,code", [(b"%PDF-1.4 not really", "unreadable"), (b"hello", "unreadable")])
def test_parse_fails_a_broken_file(tmp_path, data, code):
    with pytest.raises(indexing.Failed, match=code):
        asyncio.run(indexing.parse_pdf(write(tmp_path, data)))


def test_parse_refuses_over_2000_pages(tmp_path):
    writer = pypdf.PdfWriter()
    for _ in range(2001):
        writer.add_blank_page(10, 10)
    writer.write(path := tmp_path / "long.pdf")
    with pytest.raises(indexing.Failed, match="too_many_pages"):
        asyncio.run(indexing.parse_pdf(path))


def test_parse_is_killed_after_the_time_limit(tmp_path, monkeypatch):
    (script := tmp_path / "slow.py").write_text("import time; time.sleep(30)")
    monkeypatch.setattr(indexing, "PARSE_SCRIPT", script)
    monkeypatch.setattr(indexing, "PARSE_TIMEOUT_S", 0.5)
    started = time.monotonic()
    with pytest.raises(indexing.Failed, match="timeout"):
        asyncio.run(indexing.parse_pdf(tmp_path / "x.pdf"))
    assert time.monotonic() - started < 5


def test_the_parser_gets_no_secrets(tmp_path, monkeypatch):
    (script := tmp_path / "env.py").write_text(
        "import json, os; print(json.dumps({'pages': [json.dumps(sorted(os.environ))], 'outline': []}))")
    monkeypatch.setattr(indexing, "PARSE_SCRIPT", script)
    for name in ("TUTOR_SECRET", "OPENAI_API_KEY", "TUTOR_AGENT_TOKEN", "SUPABASE_ANON_KEY"):
        monkeypatch.setenv(name, "secret-value")
    pages, _ = asyncio.run(indexing.parse_pdf(tmp_path / "x.pdf"))
    assert "secret-value" not in pages[0] and not [k for k in json.loads(pages[0]) if "KEY" in k or "SECRET" in k
                                                    or "TOKEN" in k]


# --- the job end to end (local store, fake embeddings, real parsing) ---


def job_source(sid, size: int = 1000) -> indexing.IndexSource:
    return indexing.IndexSource(id=sid, kind="pdf", get_url="https://storage.test/signed", byte_size=size)


def serve(data: bytes):
    async def fetch(url: str) -> bytes:
        assert url == "https://storage.test/signed"
        return data
    return fetch


def test_index_one_makes_a_pdf_ready(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    data = make_pdf([page_text(i) for i in range(10)])
    out = asyncio.run(indexing.index_one(st, uid, job_source(sid, len(data)), fake_embed, serve(data)))
    assert out == {"project_id": str(pid), "busy": 0}
    r = source_row(conn, sid)
    assert r["status"] == "ready" and r["meta"]["parse_mode"] == "pages" and r["byte_size"] == len(data)
    assert r["meta"]["passages"] == sum(chunk_versions(conn, sid).values()) > 5
    assert st.catalog(pid).chapters() == ["Pages 1–5", "Pages 6–10"]
    hits = st.search(pid, "write policy freshness", [0.001] * 1536)
    assert hits and hits[0].source == "paper.pdf"


@pytest.mark.parametrize("data,code", [(make_pdf(["", " "]), "no_text"), (b"garbage", "unreadable")])
def test_index_one_fails_with_a_reason(conn, data, code):
    st = stores.local(conn)
    uid, _, sid = pending(conn)
    assert asyncio.run(indexing.index_one(st, uid, job_source(sid), fake_embed, serve(data))) is None
    assert source_row(conn, sid)["meta"] == {"error": code}


def test_index_one_checks_space_before_embedding(conn):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    conn.execute("INSERT INTO sources (project_id, name, kind, origin, status, db_bytes) "
                 "VALUES (%s, 'big.pdf', 'pdf', 'x', 'ready', %s)", (pid, 25 * MiB - 20000))

    async def must_not_embed(texts):
        pytest.fail("embedded before the space check")

    data = make_pdf([page_text(i) for i in range(10)])
    assert asyncio.run(indexing.index_one(st, uid, job_source(sid), must_not_embed, serve(data))) is None
    assert source_row(conn, sid)["meta"] == {"error": "too_big"}


def test_index_one_fails_when_embedding_breaks(conn):
    st = stores.local(conn)
    uid, _, sid = pending(conn)

    async def broken(texts):
        raise RuntimeError("model down")

    assert asyncio.run(indexing.index_one(st, uid, job_source(sid), broken, serve(make_pdf([page_text(0)])))) is None
    assert source_row(conn, sid)["meta"] == {"error": "failed"} and chunk_versions(conn, sid) == {}


def test_index_one_skips_a_source_it_cannot_claim(conn):
    st = stores.local(conn)
    _, _, sid = pending(conn)

    async def no_fetch(url):
        pytest.fail("fetched an unclaimed source")

    assert asyncio.run(indexing.index_one(st, user(conn, "b@test"), job_source(sid), fake_embed, no_fetch)) is None
    assert source_row(conn, sid)["status"] == "pending"


def test_a_ten_page_pdf_is_ready_well_within_60_seconds(conn):
    # §Step 5 target, without the network: real parsing in the subprocess, fake embeddings
    st = stores.local(conn)
    uid, _, sid = pending(conn)
    data = make_pdf([page_text(i) for i in range(10)])
    started = time.monotonic()
    asyncio.run(indexing.index_one(st, uid, job_source(sid), fake_embed, serve(data)))
    assert source_row(conn, sid)["status"] == "ready"
    assert time.monotonic() - started < 10


# --- starter prompts (§5.6) ---


def test_clean_prompts():
    assert indexing.clean_prompts([" How do caches  fail? ", 3, "how do caches fail?", "x" * 81,
                                   "Quiz me on one idea", "When is write-back worth it?", "Third?"]) == [
        "How do caches fail?", "When is write-back worth it?"]


def prompt_model(monkeypatch, output):
    monkeypatch.setattr(models, "ALLOW_MODEL_REQUESTS", False)
    indexing.prompt_agent.cache_clear()
    agent = indexing.prompt_agent()
    monkeypatch.setattr(indexing, "prompt_agent", lambda: agent)
    return agent.override(model=TestModel(custom_output_args=output))


def test_refresh_starter_prompts_after_the_last_source(conn, monkeypatch):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    data = make_pdf([page_text(i) for i in range(3)])
    body = indexing.IndexIn(user_id=uid, sources=[job_source(sid)])
    with prompt_model(monkeypatch, ["How do write policies differ?", "When is a cache stale?"]):
        asyncio.run(indexing.index_sources(st, body, fake_embed, serve(data)))
    conn2 = db.connect(TEST_URL)  # index_sources closed the store's connection
    assert conn2.execute("SELECT starter_prompts FROM tutor.projects WHERE id = %s", (pid,)).fetchone() == (
        ["How do write policies differ?", "When is a cache stale?"],)
    conn2.close()


def test_bad_prompts_keep_the_old_ones(conn, monkeypatch):
    st = stores.local(conn)
    uid, pid, sid = pending(conn)
    conn.execute("UPDATE projects SET starter_prompts = '[\"Old one?\", \"Old two?\"]' WHERE id = %s", (pid,))
    with prompt_model(monkeypatch, ["Only one good prompt?", "Quiz me on one idea"]):
        asyncio.run(indexing.refresh_starter_prompts(st, pid))  # the source isn't ready: no catalog, no call
        st.stage_source_chunks(sid, st.claim_source(sid, uid, 1)["lease"], [row(0)])
        conn.execute("UPDATE sources SET status = 'ready', version = 2 WHERE id = %s", (sid,))
        asyncio.run(indexing.refresh_starter_prompts(st, pid))
    assert conn.execute("SELECT starter_prompts FROM projects WHERE id = %s", (pid,)).fetchone() == (
        ["Old one?", "Old two?"],)


# --- /index ---


@pytest.fixture
def index_client(conn, monkeypatch):
    monkeypatch.setenv("TUTOR_SECRET", SECRET)
    monkeypatch.delenv("TUTOR_AGENT_TOKEN", raising=False)
    monkeypatch.setattr(db, "DATABASE_URL", TEST_URL)
    with TestClient(app) as c:
        yield c


def index_body(uid, sid, url="https://storage.test/signed") -> dict:
    return {"user_id": str(uid), "sources": [{"id": str(sid), "kind": "pdf", "get_url": url, "byte_size": 1000}]}


def test_index_needs_the_secret_and_a_valid_body(index_client, conn):
    uid, _, sid = pending(conn)
    assert index_client.post("/index", json=index_body(uid, sid)).status_code == 401
    bad = {"X-Tutor-Secret": SECRET}
    assert index_client.post("/index", json={"user_id": str(uid), "sources": []}, headers=bad).status_code == 400
    assert index_client.post("/index", json=index_body(uid, sid, "file:///etc/passwd"), headers=bad).status_code == 400
    assert source_row(conn, sid)["status"] == "pending"


def test_index_answers_202_then_indexes(index_client, conn, monkeypatch):
    uid, pid, sid = pending(conn)
    data = make_pdf([page_text(i) for i in range(2)])
    monkeypatch.setattr(indexing, "download", serve(data))
    monkeypatch.setattr(ingest, "embed_documents", fake_embed)
    monkeypatch.setattr(indexing, "refresh_starter_prompts", lambda *a: asyncio.sleep(0))
    r = index_client.post("/index", json=index_body(uid, sid), headers={"X-Tutor-Secret": SECRET})
    assert (r.status_code, r.json()) == (202, {"accepted": [str(sid)]})
    assert source_row(conn, sid)["status"] == "ready"  # TestClient runs the background task before returning


# --- both transports: the job over Supabase's REST API as tutor_agent ---


def test_the_job_over_rest(conn, rest_url, monkeypatch):  # noqa: F811
    token = agent_token(JWT_SECRET)
    wait_for_functions(conn, rest_url, token)
    monkeypatch.setattr(stores, "REST_PATH", "")
    st = stores.rest(rest_url, "anon-key", token)
    uid, pid, sid = pending(conn)
    data = make_pdf([page_text(i) for i in range(6)])
    out = asyncio.run(indexing.index_one(st, uid, job_source(sid, len(data)), fake_embed, serve(data)))
    assert out == {"project_id": str(pid), "busy": 0}
    assert source_row(conn, sid)["status"] == "ready" and chunk_versions(conn, sid) == {2: source_row(conn, sid)[
        "meta"]["passages"]}
    st.set_starter_prompts(pid, ["A?", "B?"])
    assert st.claim_source(sid, uid, 1) == {"claimed": False}
    st.close()


# --- Daytona (L12) ---


def test_the_sandbox_never_gets_a_storage_or_service_key():
    from agents.tutor.deploy import daytona

    env = {name: "x" for name in daytona.REQUIRED_ENV}
    secrets = {"SUPABASE_SERVICE_ROLE_KEY": "s", "SUPABASE_SECRET_KEY": "s", "SERVICE_ROLE_KEY": "s",
               "SUPABASE_STORAGE_KEY": "s", "DATABASE_URL": "postgresql://x"}
    assert daytona.sandbox_env({**env, **secrets}) == env
    assert not [n for n in (*daytona.REQUIRED_ENV, *daytona.OPTIONAL_ENV) if "SERVICE" in n or "STORAGE" in n
                or "SECRET_KEY" in n]
