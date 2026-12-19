import asyncio

from agents.tutor import db, evals
from agents.tutor.evals import admits_gap, citations, hit_rank, mrr, p95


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


def test_admits_gap_must_come_before_any_citation():
    assert admits_gap("The book doesn’t cover this. Outside knowledge: ...")
    assert admits_gap("The book doesn't cover X, but see [Pond Book › 1. Fish › Gills, p. 3].")
    assert not admits_gap("Fish breathe [Pond Book › 1. Fish › Gills, p. 3]. The book doesn't cover frogs.")
    assert not admits_gap("Here is the answer.")
    assert not admits_gap("Frogs hop [Frog Site › Frogs](https://example.test/f). The book doesn't cover toads.")
    assert admits_gap("The book doesn't cover toads; see [Frog Site › Frogs](https://example.test/f).")


def test_p95_nearest_rank():
    assert p95([float(i) for i in range(1, 21)]) == 19.0
    assert p95([3.0]) == 3.0
    assert p95([]) == 0.0


def test_main_unknown_project_one_line(conn, monkeypatch, capsys):
    from agents.tutor.tests.conftest import TEST_URL

    monkeypatch.setattr(db, "DATABASE_URL", TEST_URL)
    assert asyncio.run(evals.main("all", "Nope")) == 1
    assert capsys.readouterr().err.strip() == "no project named 'Nope'; projects: none yet"
