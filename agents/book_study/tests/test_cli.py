import psycopg
import pytest

from agents.book_study import cli, config, db
from agents.book_study.mastery import record_attempt
from agents.book_study.tests.conftest import TEST_URL

VEC = [0.0] * 1535 + [1.0]


@pytest.fixture
def test_db(conn, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_URL", TEST_URL)
    return conn


def add_section(conn, section_path: str) -> None:
    conn.execute(
        "INSERT INTO chunks (node_path, section_path, chapter, ord, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, 0, 1, 1, 'Invented filler.', %s::vector)",
        (section_path, section_path, section_path.split(" › ")[0], VEC),
    )


def test_chat_refuses_empty_db(test_db, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    assert cli.main(["chat"]) == 1
    assert "run `ingest <pdf>` first" in capsys.readouterr().err


def test_missing_openai_key_message(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert cli.main(["ingest", "x.pdf"]) == 1
    err = capsys.readouterr().err
    assert "OPENAI_API_KEY" in err and "--env-file" in err and len(err.strip().splitlines()) == 1


def test_db_down_message(monkeypatch, capsys):
    def refuse(*_a, **_k):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(db, "connect", refuse)
    assert cli.main(["progress"]) == 1
    assert "docker compose -f agents/book_study/docker-compose.yml up -d" in capsys.readouterr().err


def test_progress_lists_weakest_first(test_db, capsys):
    for p in ("Ch1 › Strong", "Ch1 › Weak", "Ch1 › Unseen", "Ch2 › Only"):
        add_section(test_db, p)
    record_attempt(test_db, "Ch1 › Strong", "Q", "A", 2, "f")
    record_attempt(test_db, "Ch1 › Weak", "Q", "A", 1, "f")
    record_attempt(test_db, "Ch1 › Weak", "Q", "A", 0, "f")
    assert cli.main(["progress"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Ch1", "  Unseen: unseen", "  Weak: 0.5", "  Strong: 2.0",
        "Ch2", "  Only: unseen",
    ]


def test_chat_repl_runs_turns_and_reports_codex_auth(test_db, monkeypatch, capsys):
    from pydantic_ai.exceptions import UserError
    from pydantic_ai.messages import ModelResponse, TextPart
    from pydantic_ai.models.function import FunctionModel

    from agents.book_study.agent import study_agent

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    add_section(test_db, "Ch1 › Basics")
    lines = iter(["hello", "again"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(lines))

    def model(messages, _info):
        if len(messages) > 1:  # second turn: history was carried over
            raise UserError("No Codex CLI credentials found. Run `codex login` first.")
        return ModelResponse(parts=[TextPart("hi there")])

    with study_agent().override(model=FunctionModel(model)):
        assert cli.main(["chat"]) == 1
    out = capsys.readouterr()
    assert "hi there" in out.out
    assert out.err.strip() == cli.CODEX_AUTH
