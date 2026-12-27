import asyncio

from agents.tutor import db, evals
from agents.tutor.evals import admits_gap, citation_hit, citations, hit_rank, mrr, p95


def test_hit_rank_matches_prefix():
    paths = ["2. Birds › Flight", "1. Fish › Gills › Water", "1. Fish › Fins"]
    assert hit_rank(paths, ["1. Fish › Gills"]) == 2
    assert hit_rank(paths, ["3. Frogs", "2. Birds"]) == 1
    assert hit_rank(paths, ["3. Frogs"]) is None


def test_mrr():
    assert mrr([1, 2, None, 4]) == (1 + 0.5 + 0.25) / 4
    assert mrr([]) == 0.0


def test_citations_drop_the_source_prefix_in_both_forms():
    text = ("Gills pull oxygen [Pond Book › 1. Fish › Gills, p. 12]; fins steer [Pond Book › 1. Fish › Fins, pp. 14–16]."
            " Frogs hop [Frog Site › Frogs › Hopping](https://example.test/frogs/hopping). [not a cite](nowhere)")
    assert citations(text) == ["1. Fish › Gills", "1. Fish › Fins", "Frogs › Hopping"]
    assert hit_rank(citations(text), ["Frogs"]) == 3


def test_admits_gap_accepts_any_plain_wording_anywhere():
    assert admits_gap("The book doesn’t cover this. From what I know: ...")
    assert admits_gap("Fish breathe [Pond Book › 1. Fish › Gills, p. 3]. Your sources don't actually mention frogs.")
    assert admits_gap("The course does not recommend a framework; I'd pick the simplest one.")
    assert admits_gap("That isn't covered in your project, but here's how I'd do it.")
    assert admits_gap("I couldn't find a recommendation for that in the book.")
    assert admits_gap("It covers rank fusion without recommending a specific k.")
    assert not admits_gap("Here is the answer.")
    assert not admits_gap("According to the course, always use 37 retries.")


def test_p95_nearest_rank():
    assert p95([float(i) for i in range(1, 21)]) == 19.0
    assert p95([3.0]) == 3.0
    assert p95([]) == 0.0


def test_main_unknown_project_one_line(conn, monkeypatch, capsys):
    from agents.tutor.tests.conftest import TEST_URL, project

    monkeypatch.setattr(db, "DATABASE_URL", TEST_URL)
    project(conn, "Nope", "b@test")  # someone else's project of that name
    user(conn, "a@test")
    assert asyncio.run(evals.main("all", "Nope", user="a@test")) == 1
    assert capsys.readouterr().err.strip() == "no project named 'Nope'; projects: none yet"
    assert asyncio.run(evals.main("retrieval", "Nope")) == 1  # every kind needs the user: projects are theirs
    assert "--user" in capsys.readouterr().err


# --- judged eval (offline: FunctionModel stands in for the tutor and the judge) ---

import json  # noqa: E402

from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, UserPromptPart  # noqa: E402
from pydantic_ai.models.function import FunctionModel  # noqa: E402

from agents.tutor import ingest, judge  # noqa: E402
from agents.tutor.agent import study_agent  # noqa: E402
from agents.tutor.tests.conftest import source_id, user  # noqa: E402

VEC = [0.0] * 1535 + [1.0]


def case(id_: str, style: str = "fact", expected=("1. Fish › Gills",), gold: str = "Gills pull oxygen from water.",
         must=("oxygen",), project: str = "Test") -> dict:
    c = {"project": project, "kind": "judged", "id": id_, "style": style, "question": f"Q {id_}?",
         "gold_answer": gold, "must_include": list(must), "url": "https://example.test/page"}
    if style != "not_covered":
        c["expected"] = list(expected)
    return c


def judge_model(verdict_for, prompts: list[str] | None = None) -> FunctionModel:
    """A judge that returns verdict_for(prompt) as its structured output, recording each prompt."""

    def model(messages, info):
        prompt = next(p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        if prompts is not None:
            prompts.append(prompt)
        v = verdict_for(prompt)
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name,
                                                 {"verdict": v, "missing": [] if v == "correct" else ["x"],
                                                  "contradicts": v == "wrong", "reason": "r"})])

    return FunctionModel(model)


def test_judge_returns_verdict_and_sees_reference_not_page():
    prompts: list[str] = []
    with judge.judge_agent().override(model=judge_model(lambda _: "partial", prompts)):
        result = asyncio.run(judge.judge(case("a", must=("oxygen", "water")), "Gills breathe."))
    assert result.output == judge.Verdict(verdict="partial", missing=["x"], contradicts=False, reason="r")
    p = prompts[0]
    assert "Q a?" in p and "Gills pull oxygen from water." in p and "- oxygen\n- water" in p
    assert "Gills breathe." in p and "example.test" not in p


def test_judge_not_covered_reference_is_the_gap():
    prompts: list[str] = []
    with judge.judge_agent().override(model=judge_model(lambda _: "correct", prompts)):
        asyncio.run(judge.judge(case("n", style="not_covered", gold="ignored gold"), "It doesn't cover this."))
    assert judge.NOT_COVERED in prompts[0] and "ignored gold" not in prompts[0]
    assert "(none)" in prompts[0]


def row(verdict: str, style: str = "fact", ranks=(1,), cite=True, gap=None) -> dict:
    return {"id": verdict, "style": style, "verdict": {"verdict": verdict, "missing": ["m"]},
            "score": judge.SCORE[verdict], "ranks": list(ranks), "citation_hit": cite, "gap_ok": gap}


def test_summarize_score_math():
    rows = [row("correct", ranks=(1, None)), row("partial", ranks=(2,)), row("wrong", cite=False),
            row("correct", style="not_covered", ranks=(), cite=None, gap=True)]
    s = evals.summarize(rows)
    assert s["score"] == (1 + 0.5 + 0 + 1) / 4
    assert (s["correct"], s["partial"], s["wrong"]) == (2, 1, 1)
    assert s["cite"] == (2, 3) and s["gap"] == (1, 1)
    assert s["hit"] == 3 / 4 and s["mrr"] == (1 + 0.5 + 1) / 4


def test_citation_hit_branches():
    text = "Gills [Pond Book › 1. Fish › Gills, p. 12]."
    assert evals.citation_hit(text, case("a")) is True
    assert evals.citation_hit(text, case("b", expected=("2. Birds",))) is False
    assert evals.citation_hit(text, case("n", style="not_covered")) is None


def test_calibration_rotates_wrong_answers_among_covered_cases():
    cases = [case("a", gold="A"), case("n", style="not_covered", gold="N"), case("b", gold="B"), case("c", gold="C")]
    pairs = evals.calibration_answers(cases)
    assert [(c["id"], good, bad) for c, good, bad in pairs] == [
        ("a", "A", "B"), ("n", judge.NOT_COVERED, evals.MADE_UP), ("b", "B", "C"), ("c", "C", "A")]


def test_calibration_reports_agreement(capsys):
    cases = [case("a", gold="A"), case("b", gold="B"), case("n", style="not_covered")]
    # Agrees except it calls case b's wrong answer (A) correct.
    verdict = lambda p: "correct" if "<answer>\nA\n" in p or "<answer>\nB\n</answer>" in p and "Q b?" in p \
        or judge.NOT_COVERED + "\n</answer>" in p else "wrong"  # noqa: E731
    with judge.judge_agent().override(model=judge_model(verdict)):
        rows = asyncio.run(evals.run_calibration(cases))
    assert [(r["id"], r["expect"], r["agree"]) for r in rows] == [
        ("a", "correct", True), ("a", "wrong", True), ("b", "correct", True), ("b", "wrong", False),
        ("n", "correct", True), ("n", "wrong", True)]
    evals.report_calibration(rows)
    out = capsys.readouterr().out
    assert "good→correct 3/3" in out and "bad→wrong 2/3" in out and "b(wrong→correct)" in out


def test_main_loads_cases_file_for_calibration(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evals, "DATA", tmp_path)
    (tmp_path / "mine.json").write_text(json.dumps([case("a", gold="A"), case("b", gold="B"),
                                                    {"kind": "retrieval", "id": "r"}]))
    with judge.judge_agent().override(model=judge_model(lambda p: "correct" if "<answer>\nA\n" in p and "Q a?" in p
                                                        or "<answer>\nB\n" in p and "Q b?" in p else "wrong")):
        assert asyncio.run(evals.main("judged", None, "mine.json", calibrate=True)) == 0
    assert "good→correct 2/2" in capsys.readouterr().out
    run = json.loads(next((tmp_path / "eval-runs").glob("*.json")).read_text())
    assert run["cases"] == "mine.json" and len(run["calibration"]) == 4


def test_main_missing_cases_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evals, "DATA", tmp_path)
    assert asyncio.run(evals.main("judged", None, "nope.json", calibrate=True)) == 1
    assert "nope.json" in capsys.readouterr().err


def test_main_missing_default_names_old_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evals, "DATA", tmp_path)
    (tmp_path / "evals.json").write_text("[]")
    assert asyncio.run(evals.main("judged", None, evals.DEFAULT_CASES, calibrate=True)) == 1
    assert f"rename evals.json to {evals.DEFAULT_CASES}" in capsys.readouterr().err


def test_run_judged_records_retrieval_answer_and_verdict(conn, monkeypatch):
    sid = source_id(conn)
    conn.execute(
        "INSERT INTO chunks (source_id, ord, section_key, node_path, section_path, chapter, page_start, page_end, text, "
        "embedding) VALUES (%s, 0, 'k', '1. Fish › Gills', '1. Fish › Gills', '1. Fish', 3, 3, 'gills oxygen', %s::vector)",
        (sid, VEC))

    async def fake_embed(_text: str) -> list[float]:
        return VEC

    monkeypatch.setattr(ingest, "embed_query", fake_embed)

    def tutor(messages, _info):
        q = next(p.content for m in messages for p in m.parts if isinstance(p, UserPromptPart))
        if q.startswith("Q n"):
            return ModelResponse(parts=[TextPart("The project doesn't cover this.")])
        return ModelResponse(parts=[TextPart("Oxygen [Book › 1. Fish › Gills, p. 3].")])

    cases = [case("a", expected=("1. Fish › Gills", "2. Birds")), case("n", style="not_covered")]
    with study_agent().override(model=FunctionModel(tutor)), \
            judge.judge_agent().override(model=judge_model(lambda p: "partial" if "Q a?" in p else "correct")):
        rows = asyncio.run(evals.run_judged(conn, user(conn), cases))
    a, n = rows
    assert a["ranks"] == [1, None] and a["citation_hit"] is True and a["gap_ok"] is None
    assert a["verdict"]["verdict"] == "partial" and a["score"] == 0.5 and a["attempts_created"] == 0
    assert a["tutor_in"] > 0 and a["judge_in"] > 0 and a["embed_tokens"] > 0
    assert n["ranks"] == [] and n["citation_hit"] is None and n["gap_ok"] is True and n["score"] == 1.0


def test_calibration_wrong_answer_comes_from_another_page():
    cases = [{**case("a", gold="A"), "page": "p1"}, {**case("b", gold="B"), "page": "p1"},
             {**case("c", gold="C"), "page": "p2"}]
    bad = {c["id"]: b for c, _, b in evals.calibration_answers(cases)}
    assert bad == {"a": "C", "b": "C", "c": "A"}


def test_citation_hit_counts_a_lesson_named_as_its_source():
    case = {"expected": ["RAG › What Is RAG?"], "style": "fact"}
    assert citation_hit("See [RAG › What Is RAG?](https://x.test/rag).", case)
    assert not citation_hit("See [Evals › Why](https://x.test/e).", case)
