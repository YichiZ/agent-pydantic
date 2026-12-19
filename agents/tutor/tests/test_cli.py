import psycopg
import pytest

from agents.tutor import cli, db
from agents.tutor.db import record_attempt
from agents.tutor.tests.conftest import TEST_URL, project, source_id, user

VEC = [0.0] * 1535 + [1.0]


@pytest.fixture
def test_db(conn, monkeypatch):
    monkeypatch.setattr(db, "DATABASE_URL", TEST_URL)
    user(conn)  # "a@test", the account the CLI tests pass as --user
    return conn


def add_section(conn, section_path: str) -> None:
    conn.execute(
        "INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, page_start, page_end, text, "
        "embedding) VALUES (%s, (SELECT count(*) FROM chunks WHERE source_id = %s), %s, %s, %s, %s, 1, 1, 'Invented filler.', %s::vector)",
        (source_id(conn), source_id(conn), section_path, section_path, section_path, section_path.split(" › ")[0], VEC),
    )


def test_chat_refuses_empty_db(test_db, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert cli.main(["chat", "--user", "a@test"]) == 1
    assert capsys.readouterr().err.strip() == cli.NO_SOURCES


def test_missing_openai_key_message(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", "x.pdf"]) == 1
    err = capsys.readouterr().err
    assert "OPENAI_API_KEY" in err and "--env-file" in err and len(err.strip().splitlines()) == 1


def test_db_down_message(monkeypatch, capsys):
    def refuse(*_a, **_k):
        raise psycopg.OperationalError('connection to server at "db.x.test", port 5432 failed: timeout\nDETAIL: more')

    monkeypatch.setattr(db, "connect", refuse)
    assert cli.main(["progress", "--user", "a@test"]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert 'port 5432 failed: timeout' in err and "DATABASE_URL" in err and "docker" not in err.lower()


def test_missing_database_url_one_line(monkeypatch, capsys):
    monkeypatch.setattr(db, "DATABASE_URL", None)
    assert cli.main(["progress", "--user", "a@test"]) == 1
    assert capsys.readouterr().err.strip() == (
        "DATABASE_URL is not set: put the Supabase session pooler URL (port 5432) in the main checkout's .env")


def test_progress_lists_weakest_first(test_db, capsys):
    for p in ("Ch1 › Strong", "Ch1 › Weak", "Ch1 › Unseen", "Ch2 › Only", "Ch3"):
        add_section(test_db, p)
    record_attempt(test_db, user(test_db), None, source_id(test_db), "Ch1 › Strong", "Ch1 › Strong", "Q", "A", 2, "f")
    record_attempt(test_db, user(test_db), None, source_id(test_db), "Ch1 › Weak", "Ch1 › Weak", "Q", "A", 1, "f")
    record_attempt(test_db, user(test_db), None, source_id(test_db), "Ch1 › Weak", "Ch1 › Weak", "Q", "A", 0, "f")
    assert cli.main(["progress", "--user", "a@test"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Book",
        "  Ch1", "    Unseen: unseen", "    Weak: 0.5", "    Strong: 2.0",
        "  Ch2", "    Only: unseen",
        "  Ch3: unseen",  # a single-level chapter is its own section
    ]


def test_chat_repl_runs_turns_and_reports_codex_auth(test_db, monkeypatch, capsys):
    from pydantic_ai.exceptions import UserError
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from agents.tutor.agent import study_agent

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    add_section(test_db, "Ch1 › Basics")
    lines = iter(["hello", "again"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(lines))

    def model(messages, _info):
        if len(messages) > 1:  # second turn: history was carried over
            raise UserError("No Codex CLI credentials found. Run `codex login` first.")
        return ModelResponse(parts=[TextPart("hi there")])

    with study_agent().override(model=FunctionModel(model)):
        assert cli.main(["chat", "--user", "a@test"]) == 1
    out = capsys.readouterr()
    assert "hi there" in out.out
    assert out.err.strip() == cli.CODEX_AUTH


def test_chat_repl_survives_model_errors(test_db, monkeypatch, capsys):
    import httpx
    import openai
    from pydantic_ai.exceptions import ModelHTTPError, UnexpectedModelBehavior
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from agents.tutor.agent import study_agent

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    add_section(test_db, "Ch1 › Basics")
    lines = iter(["one", "two", "three", "four", "quit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(lines))
    failures = [
        ModelHTTPError(500, "gpt-test", "server exploded"),
        UnexpectedModelBehavior("garbled reply"),
        openai.APIConnectionError(request=httpx.Request("POST", "https://example.invalid")),
    ]
    seen = []

    def model(messages, _info):
        seen.append(len(messages))
        if failures:
            raise failures.pop(0)
        return ModelResponse(parts=[TextPart("answered")])

    with study_agent().override(model=FunctionModel(model)):
        assert cli.main(["chat", "--user", "a@test"]) == 0
    out = capsys.readouterr()
    assert out.out.count("answered") == 1
    assert len(out.err.strip().splitlines()) == 3 and "ask again" in out.err
    assert seen == [1, 1, 1, 1]  # failed turns left no trace in the history


def test_ingest_non_pdf_one_line(test_db, monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    fake = tmp_path / "notes.pdf"
    fake.write_text("Invented plain text, not a PDF.")
    project(test_db, "P")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", str(fake)]) == 1
    assert capsys.readouterr().err.strip() == f"could not read PDF: {fake}"


def test_ingest_missing_file_one_line(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", str(tmp_path / "nope.pdf")]) == 1
    assert capsys.readouterr().err.strip() == f"no such file or folder: {tmp_path / 'nope.pdf'}"


def test_ingest_bad_openai_key_one_line(test_db, monkeypatch, capsys, tmp_path):
    from pydantic_ai.exceptions import ModelAuthenticationError

    from agents.tutor import ingest
    from agents.tutor.ingest import OutlineEntry

    class RejectingEmbedder:  # pydantic-ai wraps openai's 401 as ModelAuthenticationError
        async def embed_documents(self, _texts):
            raise ModelAuthenticationError(model_name="text-embedding-3-small", message="Incorrect API key provided")

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(ingest, "read_pdf", lambda _p: (["Alpha\nInvented words."], [OutlineEntry("Alpha", 1, 0)]))
    monkeypatch.setattr(ingest, "_embedder", lambda: RejectingEmbedder())
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4 placeholder")
    project(test_db, "P")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", str(pdf)]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "OPENAI_API_KEY" in err
    assert test_db.execute("SELECT count(*) FROM sources").fetchone()[0] == 0  # the failed ingest left no source


# --- projects, sources and capture-web ---


@pytest.fixture
def fake_ingest(monkeypatch):
    """Replaces the real ingest (no PDF parsing, no embeddings); records calls, fails when told to."""
    from agents.tutor import ingest

    calls, fail = [], []

    async def run(conn, source_id, path, **_k):
        if fail:
            raise ValueError(fail[0])
        calls.append((source_id, path))
        return 3

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(ingest, "ingest", run)
    return calls, fail


def sources(conn) -> list[tuple]:
    return conn.execute("SELECT p.name, s.name, s.kind, s.origin FROM sources s JOIN projects p ON p.id = s.project_id "
                        "ORDER BY s.name").fetchall()


def test_project_create_and_list(test_db, capsys):
    user(test_db, "b@test")
    assert cli.main(["project", "create", "Systems", "--user", "a@test"]) == 0
    assert cli.main(["project", "create", "AI", "--user", "a@test"]) == 0
    assert cli.main(["project", "create", "AI", "--user", "b@test"]) == 0  # names repeat across users
    db.upsert_source(test_db, db.project_id(test_db, "AI", user(test_db)), "Book", "pdf", "b.pdf")
    db.template_id(test_db, "agentic-system-design", create=True)
    assert cli.main(["project", "list"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "created project Systems for a@test", "created project AI for a@test", "created project AI for b@test",
        "template agentic-system-design: Agentic system design (0 sources)",
        "a@test: AI (1 source)", "a@test: Systems (0 sources)", "b@test: AI (0 sources)"]
    assert cli.main(["project", "create", "AI", "--user", "nobody@test"]) == 1
    assert capsys.readouterr().err.strip() == "no user nobody@test"


def test_ingest_into_a_template_creates_it(test_db, fake_ingest, capsys, tmp_path):
    calls, _ = fake_ingest
    pdf = tmp_path / "AI Engineering.pdf"
    pdf.write_bytes(b"%PDF-1.4 placeholder")
    assert cli.main(["ingest", "--template", "ai-engineering", str(pdf)]) == 0
    assert cli.main(["ingest", "--template", "ai-engineering", str(pdf)]) == 0  # the same template again
    assert test_db.execute("SELECT p.name, p.template_slug, p.user_id, s.name, s.status FROM projects p "
                           "JOIN sources s ON s.project_id = p.id").fetchall() == [
        ("Ai engineering", "ai-engineering", None, "AI Engineering", "ready")]
    assert cli.main(["remove-source", "--template", "ai-engineering", "AI Engineering"]) == 0
    assert sources(test_db) == []


def test_project_needs_its_owner(test_db, fake_ingest, capsys, tmp_path):
    project(test_db, "P")
    for argv in (["ingest", "--project", "P", str(tmp_path)], ["remove-source", "--project", "P", "Book"]):
        assert cli.main(argv) == 1
        assert capsys.readouterr().err.strip() == cli.NO_OWNER
    with pytest.raises(SystemExit):  # one target, not both
        cli.main(["ingest", "--project", "P", "--template", "x", str(tmp_path)])


def test_ingest_creates_then_replaces_source(test_db, fake_ingest, capsys, tmp_path):
    calls, _ = fake_ingest
    project(test_db, "P")
    pdf = tmp_path / "Invented Guide.pdf"
    pdf.write_bytes(b"%PDF-1.4 placeholder")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", str(pdf)]) == 0
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", str(pdf)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == ["created source Invented Guide: 3 chunks", "replaced source Invented Guide: 3 chunks"]
    assert sources(test_db) == [("P", "Invented Guide", "pdf", str(pdf))]
    assert calls[0][0] == calls[1][0]  # same source id both times


def test_ingest_source_name_ignores_case(test_db, fake_ingest, capsys, tmp_path):
    calls, _ = fake_ingest
    project(test_db, "P")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", "--source", "Hello Interview", str(tmp_path)]) == 0
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", "--source", "hello interview", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[1] == "replaced source hello interview: 3 chunks"
    assert calls[0][0] == calls[1][0]
    assert [s[1] for s in sources(test_db)] == ["Hello Interview"]


def test_ingest_folder_is_web_source_named_after_folder(test_db, fake_ingest, capsys, tmp_path):
    project(test_db, "P")
    folder = tmp_path / "invented-course"
    folder.mkdir()
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", str(folder)]) == 0
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", "--source", "Course", str(folder)]) == 0
    assert [s[1:3] for s in sources(test_db)] == [("Course", "web"), ("invented-course", "web")]


def test_failed_reingest_keeps_existing_source_untouched(test_db, fake_ingest, capsys, tmp_path):
    _, fail = fake_ingest
    pid = project(test_db, "P")
    db.upsert_source(test_db, pid, "Book", "pdf", "old.pdf")
    before = test_db.execute("SELECT ingested_at FROM sources").fetchone()
    pdf = tmp_path / "new.pdf"
    pdf.write_bytes(b"%PDF-1.4 placeholder")
    fail.append("no text extracted")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", "--source", "Book", str(pdf)]) == 1
    assert capsys.readouterr().err.strip() == f"Cannot ingest {pdf}: no text extracted"
    assert sources(test_db) == [("P", "Book", "pdf", "old.pdf")]
    assert test_db.execute("SELECT ingested_at FROM sources").fetchone() == before


def test_ingest_refuses_kind_change(test_db, fake_ingest, capsys, tmp_path):
    pid = project(test_db, "P")
    db.upsert_source(test_db, pid, "Book", "pdf", "old.pdf")
    assert cli.main(["ingest", "--user", "a@test", "--project", "P", "--source", "Book", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "'Book' is a pdf source" in err


def test_unknown_or_ambiguous_project_lists_projects(test_db, fake_ingest, capsys, tmp_path):
    project(test_db, "Alpha")
    project(test_db, "Beta")
    project(test_db, "Delta", "b@test")  # someone else's
    assert cli.main(["ingest", "--user", "a@test", "--project", "Gamma", str(tmp_path)]) == 1
    assert capsys.readouterr().err.strip() == "no project named 'Gamma'; projects: Alpha, Beta"
    for argv in (["chat", "--user", "a@test"], ["progress", "--user", "a@test"]):
        assert cli.main(argv) == 1
        assert capsys.readouterr().err.strip() == "pick a project with --project; projects: Alpha, Beta"


def test_remove_source(test_db, capsys):
    pid = project(test_db, "P")
    db.upsert_source(test_db, pid, "Book", "pdf", "b.pdf")
    assert cli.main(["remove-source", "--user", "a@test", "--project", "P", "Book"]) == 0
    assert "removed source Book" in capsys.readouterr().out
    assert sources(test_db) == []
    assert cli.main(["remove-source", "--user", "a@test", "--project", "P", "Book"]) == 1
    assert capsys.readouterr().err.strip() == "no source named 'Book' in this project"


def test_progress_lists_sections_in_ingest_order(test_db, capsys):
    pid = project(test_db, "Two")
    first = db.upsert_source(test_db, pid, "Beta", "pdf", "b.pdf")
    second = db.upsert_source(test_db, pid, "Alpha", "pdf", "a.pdf")
    # book order differs from name order, and rows go in out of order
    for sid, ord_, path in ((second, 1, "X"), (first, 1, "A"), (second, 0, "Y"), (first, 0, "Z")):
        test_db.execute(
            "INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, text, embedding) "
            "VALUES (%s, %s, %s, %s, %s, %s, 'Invented filler.', %s::vector)", (sid, ord_, path, path, path, path, VEC))
    assert cli.main(["progress", "--project", "Two", "--user", "a@test"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Alpha", "  Y: unseen", "  X: unseen", "Beta", "  Z: unseen", "  A: unseen"]


def test_progress_groups_by_source_then_chapter(test_db, capsys):
    pid = project(test_db, "Mixed")
    project(test_db, "Other")
    pdf = db.upsert_source(test_db, pid, "Guide", "pdf", "g.pdf")
    web = db.upsert_source(test_db, pid, "Course", "web", "data/web/course")
    for sid, key, path in ((pdf, "Ch1 › A", "Ch1 › A"), (pdf, "Ch1 › B", "Ch1 › B"),
                           (web, "https://x.test/l1", "Lesson One"), (web, "https://x.test/l2", "Lesson Two")):
        test_db.execute(
            "INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, text, embedding) "
            "VALUES (%s, (SELECT count(*) FROM chunks WHERE source_id = %s), %s, %s, %s, %s, 'Invented filler.', %s::vector)",
            (sid, sid, key, path, path, path.split(" › ")[0], VEC))
    record_attempt(test_db, user(test_db), None, pdf, "Ch1 › A", "Ch1 › A", "Q", "A", 2, "f")
    record_attempt(test_db, user(test_db), None, web, "https://x.test/l1", "Lesson One", "Q", "A", 1, "f")
    assert cli.main(["progress", "--project", "Mixed", "--user", "a@test"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Course", "  Lesson Two: unseen", "  Lesson One: 1.0",
        "Guide", "  Ch1", "    B: unseen", "    A: 2.0",
    ]


def test_chat_uses_named_project(test_db, monkeypatch, capsys):
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from agents.tutor.agent import study_agent

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    add_section(test_db, "Ch1 › Basics")  # project "Test"
    project(test_db, "Empty")
    assert cli.main(["chat", "--project", "Empty", "--user", "a@test"]) == 1
    assert capsys.readouterr().err.strip() == cli.NO_SOURCES
    lines = iter(["hello", "quit"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(lines))
    with study_agent().override(model=FunctionModel(lambda _m, _i: ModelResponse(parts=[TextPart("hi")]))):
        assert cli.main(["chat", "--project", "Test", "--user", "a@test"]) == 0
    assert "hi" in capsys.readouterr().out


def test_capture_web(monkeypatch, capsys, tmp_path):
    from agents.tutor import capture
    from agents.tutor.capture import CaptureResult

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)  # capture needs no key and no database
    monkeypatch.setattr(db, "DATABASE_URL", None)
    monkeypatch.setattr(db, "connect", lambda *_a, **_k: pytest.fail("capture-web must not touch the database"))
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path)
    seen = {}

    def fake_capture(start_url, out_dir, prefix, exclude, single, max_pages, profile_dir, **_k):
        seen.update(url=start_url, out=out_dir, prefix=prefix, exclude=exclude, single=single, max_pages=max_pages,
                    profile=profile_dir, existing=sorted(p.name for p in out_dir.glob("*")))
        return CaptureResult([out_dir / "intro.md"], [("https://x.test/c/paid", "sign-in")])

    monkeypatch.setattr(capture, "capture", fake_capture)
    folder = tmp_path / "web" / "invented-course-2"
    folder.mkdir(parents=True)
    (folder / "stale.md").write_text("old")
    argv = ["capture-web", "https://x.test/c/intro", "--source", "Invented Course 2!", "--prefix", "/c/",
            "--exclude", "quiz", "--exclude", "admin", "--max-pages", "5"]  # repeated; "--exclude a b" works too
    assert cli.main(argv) == 0
    assert seen == dict(url="https://x.test/c/intro", out=folder, prefix="/c/", exclude={"quiz", "admin"},
                        single=False, max_pages=5, profile=tmp_path / "browser-profile", existing=["stale.md"])
    out = capsys.readouterr().out
    assert "saved 1 page" in out and "skipped https://x.test/c/paid: sign-in" in out and str(folder) in out
    assert cli.main(["capture-web", "https://x.test/c/intro", "--source", "Invented Course 2!", "--single",
                     "--replace"]) == 0
    assert seen["existing"] == [] and seen["single"] and seen["max_pages"] == 50 and seen["prefix"] is None


def test_capture_web_rejects_unusable_name(monkeypatch, capsys):
    assert cli.main(["capture-web", "https://x.test/", "--source", "!!!"]) == 1
    assert len(capsys.readouterr().err.strip().splitlines()) == 1


def test_progress_requires_user(test_db, capsys):
    add_section(test_db, "Ch1 › Basics")
    assert cli.main(["progress"]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1 and "--user" in err
    assert cli.main(["progress", "--user", "nobody@test"]) == 1
    assert capsys.readouterr().err.strip() == "no user nobody@test"


def test_serve_runs_uvicorn(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("TUTOR_SECRET", "s")
    assert cli.main(["serve"]) == 0
    assert cli.main(["serve", "--host", "127.0.0.1", "--port", "9000"]) == 0
    assert calls == [("agents.tutor.server:app", {"host": "0.0.0.0", "port": 8000}),
                     ("agents.tutor.server:app", {"host": "127.0.0.1", "port": 9000})]


def test_serve_refuses_without_secret(monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("TUTOR_SECRET", raising=False)
    assert cli.main(["serve"]) == 1
    assert "TUTOR_SECRET" in capsys.readouterr().err


def test_migrate_sets_up_browser_access(test_db, capsys):
    test_db.execute("DROP SCHEMA tutor CASCADE")
    db.init_db(test_db)  # what the other commands run: tables only
    assert cli.main(["migrate"]) == 0
    assert capsys.readouterr().out.strip() == "tutor schema migrated"
    assert test_db.execute("SELECT relrowsecurity FROM pg_class WHERE oid = 'tutor.chats'::regclass").fetchone()[0]
    assert test_db.execute("SELECT 1 FROM pg_views WHERE schemaname = 'tutor' AND viewname = 'chat_messages'").fetchone()
