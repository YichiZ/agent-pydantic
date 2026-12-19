import random
from types import SimpleNamespace

from pydantic_ai.messages import ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import FunctionModel

from agents.book_study import ingest
from agents.book_study.agent import KEEP_MESSAGES, Deps, keep_recent, start_quiz, study_agent
from agents.book_study.db import record_attempt
from agents.book_study.tests.conftest import source_id

VEC = [0.0] * 1535 + [1.0]


def add(conn, node_path: str, text: str, page: int, page_end: int | None = None) -> None:
    section_path = " › ".join(node_path.split(" › ")[:2])
    conn.execute(
        "INSERT INTO chunks (source_id, section_key, node_path, section_path, chapter, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (source_id(conn), section_path, node_path, section_path, node_path.split(" › ")[0], page, page_end or page, text, VEC),
    )


def call_tool(conn, tool: str, args: dict) -> str:
    """Run the agent with a model that calls `tool` once, then echoes the tool's return as its output."""

    def model(messages, _info):
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if returns:
            return ModelResponse(parts=[TextPart(str(returns[-1].content))])
        return ModelResponse(parts=[ToolCallPart(tool, args)])

    with study_agent().override(model=FunctionModel(model)):
        return study_agent().run_sync("go", deps=Deps(conn, random.Random(0))).output


async def fake_embed(_text: str) -> list[float]:
    return VEC


def test_record_grade_tool_persists(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    out = call_tool(conn, "record_grade", {"section_path": "A › A1", "question": "Why?", "user_answer": "Because.",
                                           "score": 1, "feedback": "Partly right."})
    assert out == "Recorded."
    assert conn.execute("SELECT section_path, score FROM attempts").fetchall() == [("A › A1", 1)]


def test_record_grade_unknown_section_not_saved(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    calls = []

    def model(messages, _info):
        calls.append(1)
        if len(calls) == 1:
            return ModelResponse(parts=[ToolCallPart("record_grade", {
                "section_path": "Nope › X", "question": "Q", "user_answer": "A", "score": 0, "feedback": "f"})])
        return ModelResponse(parts=[TextPart("done")])

    with study_agent().override(model=FunctionModel(model)):
        study_agent().run_sync("go", deps=Deps(conn, random.Random(0)))
    assert conn.execute("SELECT count(*) FROM attempts").fetchone() == (0,)


def test_start_quiz_unknown_scope_message(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    assert "no section matches Zebra" in call_tool(conn, "start_quiz", {"scope": "Zebra"})


def test_start_quiz_returns_section_passages(conn):
    add(conn, "A › A1", "First invented passage.", 3)
    add(conn, "A › A1 › Deep", "Second invented passage.", 4, 5)
    add(conn, "B › B1", "Other chapter.", 9)
    out = call_tool(conn, "start_quiz", {"scope": "A"})
    assert out.startswith("Section: A › A1")
    assert "[A › A1, p. 3]\nFirst invented passage." in out
    assert "[A › A1 › Deep, pp. 4–5]\nSecond invented passage." in out
    assert "Other chapter." not in out


def test_search_book_formats_citations(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "A › A1", "Widgets spin gears.", 3)
    out = call_tool(conn, "search_book", {"query": "widgets"})
    assert "[A › A1, p. 3]\nWidgets spin gears." in out


def test_search_book_chapter_filter(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › One", "Gears in chapter one.", 1)
    add(conn, "10. Later › Ten", "Gears in chapter ten.", 50)
    out = call_tool(conn, "search_book", {"query": "gears", "chapter": "1. intro"})
    assert "chapter one" in out and "chapter ten" not in out


def test_search_book_unknown_chapter_lists_chapters(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › One", "Gears in chapter one.", 1)
    add(conn, "10. Later › Ten", "Gears in chapter ten.", 50)
    out = call_tool(conn, "search_book", {"query": "gears", "chapter": "Zebra"})
    assert "1. Intro" in out and "10. Later" in out and "Gears" not in out


def ctx(conn, seed: int = 0) -> SimpleNamespace:
    return SimpleNamespace(deps=Deps(conn, random.Random(seed)))


def test_start_quiz_chapter_number_scope_skips_longer_numbers(conn):
    add(conn, "1. Alpha › Gears", "Invented alpha passage.", 1)
    add(conn, "10. Beta › Gears", "Invented beta passage.", 50)
    for scope in ("1.", "1"):
        for seed in range(30):
            assert start_quiz(ctx(conn, seed), scope).startswith("Section: 1. Alpha › Gears"), scope


def test_start_quiz_samples_every_passage_over_calls(conn):
    for i in range(10):
        add(conn, f"A › A1 › Part {i}", f"Invented passage {i}.", i + 1)
    c, seen = ctx(conn), set()
    for _ in range(40):
        out = start_quiz(c, "A")
        assert out.count("Invented passage") == 6
        found = [i for i in range(10) if f"Invented passage {i}." in out]
        assert [out.index(f"passage {i}.") for i in found] == sorted(out.index(f"passage {i}.") for i in found)
        seen.update(found)
    assert seen == set(range(10))


def test_start_quiz_lists_recent_questions(conn):
    add(conn, "A › A1", "Invented passage.", 1)
    for q in ("Old question?", "Why gears?", "How widgets?", "When sprockets?"):
        record_attempt(conn, source_id(conn), "A › A1", "A › A1", q, "answer", 1, "feedback")
    out = start_quiz(ctx(conn), "A")
    recent = out.split("Recently asked (don't repeat):\n")[1]
    assert recent.splitlines() == ["- When sprockets?", "- How widgets?", "- Why gears?"]


def user(text: str) -> ModelRequest:
    return ModelRequest(parts=[UserPromptPart(text)])


def tool_turn(n: int) -> list:
    return [ModelResponse(parts=[ToolCallPart("search_book", {"query": "q"}, tool_call_id=f"c{n}")]),
            ModelRequest(parts=[ToolReturnPart("search_book", "passages", tool_call_id=f"c{n}")])]


def test_keep_recent_short_history_unchanged():
    msgs = [user("hi"), ModelResponse(parts=[TextPart("hello")])]
    assert keep_recent(msgs) == msgs


def test_keep_recent_trims_to_a_user_turn():
    msgs = []
    for n in range(20):  # each turn: user, tool call, tool return, answer = 4 messages
        msgs += [user(f"q{n}"), *tool_turn(n), ModelResponse(parts=[TextPart(f"a{n}")])]
    kept = keep_recent(msgs)
    assert len(kept) <= KEEP_MESSAGES
    assert kept[0].parts[0].content == "q13" and kept[-1] is msgs[-1]


def test_keep_recent_keeps_all_without_a_safe_start():
    msgs = [user("q")]
    for n in range(KEEP_MESSAGES):
        msgs += tool_turn(n)
    assert keep_recent(msgs) == msgs
