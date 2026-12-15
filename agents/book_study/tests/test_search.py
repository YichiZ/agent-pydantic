from agents.book_study.search import Hit, rrf, search

DIM = 1536


def unit(i: int) -> list[float]:
    v = [0.0] * DIM
    v[i] = 1.0
    return v


def add(conn, section_path: str, text: str, vec: list[float], page: int = 1) -> None:
    conn.execute(
        "INSERT INTO chunks (node_path, section_path, chapter, ord, page_start, page_end, text, embedding) "
        "VALUES (%s, %s, %s, 0, %s, %s, %s, %s::vector)",
        (section_path, section_path, section_path.split(" › ")[0], page, page, text, vec),
    )


def test_rrf_prefers_items_in_both_lists():
    assert rrf([[1, 2], [3, 2]]) == [2, 1, 3]


def test_search_keyword_leg_finds_exact_term(conn):
    add(conn, "Ch1 › Basics", "Widgets are assembled from small gears.", unit(0), page=3)
    add(conn, "Ch2 › Tuning", "LoRA adapters fine-tune a frozen model cheaply.", unit(1), page=7)
    hits = search(conn, "LoRA", unit(2), k=1)
    assert hits == [Hit("Ch2 › Tuning", "Ch2 › Tuning", 7, 7, "LoRA adapters fine-tune a frozen model cheaply.")]


def test_search_vector_leg_works_with_stopword_query(conn):
    add(conn, "Ch1 › Basics", "Widgets are assembled from small gears.", unit(0))
    add(conn, "Ch2 › Tuning", "Gadgets hum quietly.", unit(1))
    assert [h.section_path for h in search(conn, "the", unit(1), k=1)] == ["Ch2 › Tuning"]


def test_search_section_prefix_filters(conn):
    add(conn, "Ch1 › Basics", "Gears turn widgets.", unit(0))
    add(conn, "Ch2 › Tuning", "Gears turn gadgets.", unit(1))
    add(conn, "Ch1_x › Odd", "Gears turn sprockets.", unit(2))
    hits = search(conn, "gears", unit(0), section_prefix="Ch2")
    assert [h.section_path for h in hits] == ["Ch2 › Tuning"]
    # `_` is literal, so "Ch1_" does not match "Ch1 ›".
    assert [h.section_path for h in search(conn, "gears", unit(0), section_prefix="Ch1_")] == ["Ch1_x › Odd"]


def test_search_empty_db_returns_empty(conn):
    assert search(conn, "anything", unit(0)) == []
