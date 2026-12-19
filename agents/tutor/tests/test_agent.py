import random
from types import SimpleNamespace

import pytest
from pydantic_ai import ModelRetry
from pydantic_ai.messages import (ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart,
                                  UserPromptPart)
from pydantic_ai.models.function import FunctionModel

from agents.tutor import db, ingest
from agents.tutor.agent import (KEEP_MESSAGES, Deps, _format, keep_recent, record_grade, split_suggestions, start_quiz,
                                study_agent, without_suggestions)
from agents.tutor.db import record_attempt
from agents.tutor.store import Hit
from agents.tutor.tests.conftest import project, source_id
from agents.tutor.tests.conftest import user as new_user

VEC = [0.0] * 1535 + [1.0]


def add(conn, node_path: str, text: str, page: int | None, page_end: int | None = None, source: str = "Book",
        url: str | None = None) -> None:
    section_path = " › ".join(node_path.split(" › ")[:2])
    sid = source_id(conn)
    if source != "Book":
        sid = db.upsert_source(conn, project(conn), source, "web", "data/web/x")
    conn.execute(
        "INSERT INTO chunks (source_id, ord, section_key, url, node_path, section_path, chapter, page_start, page_end, text, "
        "embedding) VALUES (%s, (SELECT count(*) FROM chunks WHERE source_id = %s), %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
        (sid, sid, url or section_path, url, node_path, section_path, node_path.split(" › ")[0], page,
         page_end or page, text, VEC),
    )


def call_tool(conn, tool: str, args: dict) -> str:
    """Run the agent with a model that calls `tool` once, then echoes the tool's return as its output."""

    def model(messages, _info):
        returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
        if returns:
            return ModelResponse(parts=[TextPart(str(returns[-1].content))])
        return ModelResponse(parts=[ToolCallPart(tool, args)])

    with study_agent().override(model=FunctionModel(model)):
        return study_agent().run_sync("go", deps=deps(conn)).output


def deps(conn, seed: int = 0) -> Deps:
    source_id(conn)  # the Test project exists even before any chunk
    return Deps(db.local(conn), random.Random(seed), project(conn), new_user(conn))


async def fake_embed(_text: str) -> list[float]:
    return VEC


def test_record_grade_tool_persists(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    out = call_tool(conn, "record_grade", {"source": "Book", "section": "A › A1", "question": "Why?", "user_answer": "Because.",
                                           "score": 1, "feedback": "Partly right."})
    assert out == "Recorded."
    assert conn.execute("SELECT section_path, score FROM attempts").fetchall() == [("A › A1", 1)]


def test_record_grade_unknown_section_retries(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    add(conn, "W › W1", "Invented web filler.", None, source="Web", url="https://ex.test/w")
    calls, retry = [], []

    def model(messages, _info):
        calls.append(1)
        if len(calls) == 1:  # "A › A1" exists, but in Book, not in the named source
            return ModelResponse(parts=[ToolCallPart("record_grade", {
                "source": "Web", "section": "A › A1", "question": "Q", "user_answer": "A", "score": 0,
                "feedback": "f"})])
        retry.extend(str(p) for p in messages[-1].parts)
        return ModelResponse(parts=[TextPart("done")])

    with study_agent().override(model=FunctionModel(model)):
        study_agent().run_sync("go", deps=deps(conn))
    assert "use the exact Source and Section" in " ".join(retry)
    assert conn.execute("SELECT count(*) FROM attempts").fetchone() == (0,)


def test_record_grade_resolves_within_named_source(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    add(conn, "A › A1", "Invented web filler.", None, source="Web", url="https://ex.test/a")
    out = call_tool(conn, "record_grade", {"source": "Web", "section": "A › A1", "question": "Why?",
                                           "user_answer": "Because.", "score": 2, "feedback": "Right."})
    assert out == "Recorded."
    assert conn.execute("SELECT s.name, a.section_key FROM attempts a JOIN sources s ON s.id = a.source_id"
                        ).fetchall() == [("Web", "https://ex.test/a")]


def test_start_quiz_unknown_scope_message(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    assert "no section matches Zebra" in call_tool(conn, "start_quiz", {"scope": "Zebra"})


def test_start_quiz_returns_section_passages(conn):
    add(conn, "A › A1", "First invented passage.", 3)
    add(conn, "A › A1 › Deep", "Second invented passage.", 4, 5)
    add(conn, "B › B1", "Other chapter.", 9)
    out = call_tool(conn, "start_quiz", {"scope": "A"})
    assert out.startswith("Source: Book\nSection: A › A1")
    assert "[Book › A › A1, p. 3]\nFirst invented passage." in out
    assert "[Book › A › A1 › Deep, pp. 4–5]\nSecond invented passage." in out
    assert "Other chapter." not in out


def test_start_quiz_prints_source_and_section(conn):
    add(conn, "Alpha", "Invented alpha gears.", 3)
    assert call_tool(conn, "start_quiz", {"scope": "Book"}).startswith("Source: Book\nSection: Alpha\n")


def test_start_quiz_web_scope_and_link(conn):
    add(conn, "Alpha › One", "Invented alpha gears.", 3)
    add(conn, "Widget Basics › Gears", "Invented web gears.", None, source="Web", url="https://ex.test/learn/w/basics")
    out = start_quiz(ctx(conn), "Web")
    assert out.startswith("Source: Web\nSection: Widget Basics › Gears\n")
    assert "[Web › Widget Basics › Gears](https://ex.test/learn/w/basics)\nInvented web gears." in out


def test_start_quiz_chapter_scope_across_sources_skips_longer_numbers(conn):
    add(conn, "1. Alpha › Gears", "Invented book passage.", 1)
    add(conn, "11. Alpha › Gears", "Invented later passage.", 9)
    add(conn, "1. Alpha › Cogs", "Invented web passage.", None, source="Web", url="https://ex.test/1")
    seen = {start_quiz(ctx(conn, seed), "1. Alpha").split("\n")[0] for seed in range(30)}
    assert seen == {"Source: Book", "Source: Web"}
    for seed in range(30):
        assert "later" not in start_quiz(ctx(conn, seed), "1. Alpha")


def test_start_quiz_chapter_scope_finds_single_level_web_page(conn):
    add(conn, "RAG", "Invented web passage on retrieval.", None, source="Web", url="https://ex.test/rag")
    add(conn, "11. RAG Systems › Intro", "Invented book passage on retrieval.", 4)
    for seed in range(30):
        out = start_quiz(ctx(conn, seed), "RAG")
        assert out.startswith("Source: Web\nSection: RAG\n"), out
        assert "[Web › RAG](https://ex.test/rag)" in out


def test_source_names_match_case_insensitively(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "Alpha", "Invented book gear text.", 3)
    add(conn, "Widget Basics › Gears", "Invented web gear text.", None, source="Web", url="https://ex.test/learn/w/basics")
    out = call_tool(conn, "search_sources", {"query": "gear", "source": "web"})
    assert "Invented web gear text." in out and "book gear" not in out
    out = call_tool(conn, "record_grade", {"source": "web", "section": "Widget Basics › Gears", "question": "Why?",
                                           "user_answer": "Because.", "score": 2, "feedback": "Right."})
    assert out == "Recorded."


def test_search_labels_web_and_pdf(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "Alpha", "Invented book gear text.", 3)
    add(conn, "Widget Basics › Gears", "Invented web gear text.", None, source="Web", url="https://ex.test/learn/w/basics")
    out = call_tool(conn, "search_sources", {"query": "gear"})
    assert "[Web › Widget Basics › Gears](https://ex.test/learn/w/basics)\nInvented web gear text." in out
    assert "[Book › Alpha, p. 3]\nInvented book gear text." in out


def test_search_filters_by_source(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "Alpha", "Invented book gear text.", 3)
    add(conn, "Widget Basics › Gears", "Invented web gear text.", None, source="Web", url="https://ex.test/learn/w/basics")
    out = call_tool(conn, "search_sources", {"query": "gear", "source": "Book"})
    assert "Invented book gear text." in out and "https://" not in out


def test_search_unknown_source_lists_sources(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "Alpha", "Invented book gear text.", 3)
    add(conn, "Widget Basics › Gears", "Invented web gear text.", None, source="Web", url="https://ex.test/learn/w/basics")
    out = call_tool(conn, "search_sources", {"query": "gear", "source": "Zebra"})
    assert "Book" in out and "Web" in out and "gear text" not in out


def test_search_chapter_within_chosen_source(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › One", "Gears in the book.", 1)
    add(conn, "Widget Basics › Gears", "Gears on the web.", None, source="Web", url="https://ex.test/learn/w/basics")
    out = call_tool(conn, "search_sources", {"query": "gears", "source": "Web", "chapter": "1. intro"})
    assert "Widget Basics" in out and "Gears in the book" not in out  # chapter unknown in Web: lists Web's chapters


def test_search_sources_chapter_filter(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › One", "Gears in chapter one.", 1)
    add(conn, "10. Later › Ten", "Gears in chapter ten.", 50)
    out = call_tool(conn, "search_sources", {"query": "gears", "chapter": "1. intro"})
    assert "chapter one" in out and "chapter ten" not in out


def test_search_sources_unknown_chapter_lists_chapters(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › One", "Gears in chapter one.", 1)
    add(conn, "10. Later › Ten", "Gears in chapter ten.", 50)
    out = call_tool(conn, "search_sources", {"query": "gears", "chapter": "Zebra"})
    assert "1. Intro" in out and "10. Later" in out and "Gears" not in out


def ctx(conn, seed: int = 0) -> SimpleNamespace:
    return SimpleNamespace(deps=deps(conn, seed))


def lessons(conn) -> None:
    """Book "Book", and lessons "RAG" and "Evals" in collection Hello Interview (their passages start with the
    lesson title, as a lesson's do)."""
    add(conn, "1. Intro › One", "Invented book gear text.", 1)
    for title in ("RAG", "Evals"):
        add(conn, f"{title} › Gears", f"Invented {title} gear text.", None, source=title, url=f"https://ex.test/{title}")
        conn.execute("UPDATE sources SET meta = '{\"collection\": \"Hello Interview\"}' WHERE name = %s", (title,))


@pytest.mark.parametrize("hit, label", [
    (Hit("RAG › What Is RAG?", "RAG", None, None, "t", "RAG", "https://x.test/rag"),
     "[RAG › What Is RAG?](https://x.test/rag)"),  # a lesson: the title isn't repeated
    # a lesson's top passage keeps "RAG › RAG": the web app shows a link as a citation only if it has a " › "
    (Hit("RAG", "RAG", None, None, "t", "RAG", "https://x.test/rag"), "[RAG › RAG](https://x.test/rag)"),
    (Hit("RAGged › X", "RAGged", None, None, "t", "RAG", "https://x.test/r"), "[RAG › RAGged › X](https://x.test/r)"),
    (Hit("1. Intro › A", "1. Intro › A", 3, 3, "t", "Book", None), "[Book › 1. Intro › A, p. 3]"),
])
def test_citation_drops_a_leading_segment_that_repeats_the_source(hit, label):
    assert _format(hit) == f"{label}\nt"


def test_search_by_collection_covers_its_lessons(conn, monkeypatch):
    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    lessons(conn)
    out = call_tool(conn, "search_sources", {"query": "gear", "source": "hello interview"})
    assert "Invented RAG gear text." in out and "Invented Evals gear text." in out and "book" not in out
    assert "[RAG › Gears](https://ex.test/RAG)" in out
    out = call_tool(conn, "search_sources", {"query": "gear", "source": "Hello Interview", "chapter": "evals"})
    assert "Invented Evals gear text." in out and "RAG gear" not in out
    out = call_tool(conn, "search_sources", {"query": "gear", "source": "RAG"})  # a lesson by its own name
    assert "Invented RAG gear text." in out and "Evals" not in out


def test_quiz_on_a_collection_picks_among_its_lessons(conn):
    lessons(conn)
    seen = {start_quiz(ctx(conn, seed), "Hello Interview").split("\n")[0] for seed in range(30)}
    assert seen == {"Source: RAG", "Source: Evals"}


def test_start_quiz_chapter_number_scope_skips_longer_numbers(conn):
    add(conn, "1. Alpha › Gears", "Invented alpha passage.", 1)
    add(conn, "10. Beta › Gears", "Invented beta passage.", 50)
    for scope in ("1.", "1"):
        for seed in range(30):
            assert start_quiz(ctx(conn, seed), scope).startswith("Source: Book\nSection: 1. Alpha › Gears"), scope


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
        record_attempt(conn, new_user(conn), None, source_id(conn), "A › A1", "A › A1", q, "answer", 1, "feedback")
    out = start_quiz(ctx(conn), "A")
    recent = out.split("Recently asked (don't repeat):\n")[1]
    assert recent.splitlines() == ["- When sprockets?", "- How widgets?", "- Why gears?"]


def user(text: str) -> ModelRequest:
    return ModelRequest(parts=[UserPromptPart(text)])


def tool_turn(n: int) -> list:
    return [ModelResponse(parts=[ToolCallPart("search_sources", {"query": "q"}, tool_call_id=f"c{n}")]),
            ModelRequest(parts=[ToolReturnPart("search_sources", "passages", tool_call_id=f"c{n}")])]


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


def test_record_grade_files_user_and_chat(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    a = new_user(conn, "a@test")
    d = Deps(db.local(conn), random.Random(0), project(conn), user_id=a, chat_id=None)
    record_grade(SimpleNamespace(deps=d), "Book", "A › A1", "Why?", "Because.", 1, "Partly right.")
    assert conn.execute("SELECT user_id, chat_id FROM attempts").fetchall() == [(a, None)]


def test_search_sources_keeps_store_calls_off_the_event_loop(conn, monkeypatch):
    # a blocking REST call on the loop would stall every other turn and /health
    import asyncio

    monkeypatch.setattr(ingest, "embed_query", fake_embed)
    add(conn, "1. Intro › One", "Gears in chapter one.", 1)
    real, on_loop = deps(conn), []

    class Spy:
        def __getattr__(self, name):
            def call(*args, **kwargs):
                try:
                    asyncio.get_running_loop()
                    on_loop.append(name)
                except RuntimeError:
                    pass
                return getattr(real.store, name)(*args, **kwargs)
            return call

    d = Deps(Spy(), real.rng, real.project_id, real.user_id)

    def model(messages, _info):
        if any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart("search_sources", {"query": "gears", "source": "Book",
                                                                    "chapter": "1"})])

    with study_agent().override(model=FunctionModel(model)):
        study_agent().run_sync("go", deps=d)
    assert on_loop == []


# --- quiz flags (§5.8): set only when the tool succeeds ---


def test_start_quiz_sets_flags_only_when_a_section_matches(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    c = ctx(conn)
    start_quiz(c, "Zebra")
    assert (c.deps.quiz, c.deps.quiz_section) == (None, None)
    start_quiz(c, "A")
    assert (c.deps.quiz, c.deps.quiz_section) == ("started", "A › A1")


def test_record_grade_sets_graded_only_after_saving(conn):
    add(conn, "A › A1", "Invented filler about widgets.", 3)
    c = ctx(conn)
    args = {"question": "Q", "user_answer": "A", "score": 0, "feedback": "f"}
    with pytest.raises(ModelRetry):
        record_grade(c, "Book", "Nope", **args)
    assert c.deps.quiz is None
    start_quiz(c, "A")
    record_grade(c, "Book", "A › A1", **args)
    assert c.deps.quiz == "graded"  # the last quiz tool wins


# --- suggestions: a trailing <suggestions> block ---


@pytest.mark.parametrize("text, expected", [
    ("Answer.\n\n<suggestions>\nQuiz me on this\nGo deeper\n</suggestions>", ("Answer.", ["Quiz me on this", "Go deeper"])),
    ("Answer.<suggestions>- One\n2. Two\n* Three\n</suggestions>  \n", ("Answer.", ["One", "Two", "Three"])),
    ("Answer.\n<suggestions>\nA\nB\nC\nD\n</suggestions>", ("Answer.", ["A", "B", "C"])),  # at most 3
    ("Answer.\n<suggestions>\n  Same  \nsame\n\nOther\n</suggestions>", ("Answer.", ["Same", "Other"])),
    ("Answer.\n<suggestions>\n" + "x" * 81 + "\nShort\n</suggestions>", ("Answer.", ["Short"])),
    ("Answer.\n<suggestions>\n</suggestions>", ("Answer.", [])),
    ("Answer.\n<suggestions>\nCut off mid", ("Answer.", [])),  # broken block: dropped, no suggestions
    ("Answer with no block.", ("Answer with no block.", [])),
    ("Use <suggestions>\nA\n</suggestions> tags like this.", ("Use <suggestions>\nA\n</suggestions> tags like this.", [])),
    ("", ("", [])),
])
def test_split_suggestions(text, expected):
    assert split_suggestions(text) == expected


def test_without_suggestions_strips_the_final_text_part_without_mutating():
    reply = ModelResponse(parts=[ToolCallPart("search_sources", {"query": "q"}),
                                 TextPart("Answer.\n<suggestions>\nNext\n</suggestions>")])
    messages = [ModelRequest(parts=[UserPromptPart("Q")]), reply]
    out, suggestions = without_suggestions(messages)
    assert suggestions == ["Next"]
    assert out[0] is messages[0] and out[-1].parts[0] is reply.parts[0]
    assert out[-1].parts[1].content == "Answer."
    assert reply.parts[1].content.endswith("</suggestions>")  # the original is untouched


def test_without_suggestions_leaves_other_endings_alone():
    messages = [ModelRequest(parts=[UserPromptPart("Q")])]
    assert without_suggestions(messages) == (messages, [])
