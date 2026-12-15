import logging

from agents.book_study.outline import OutlineEntry, build_nodes


def by_title(nodes):
    return {n.path.split(" › ")[-1]: n for n in nodes}


def test_two_subsections_on_one_page():
    pages = ["Alpha\nalpha intro words\nAlpha One\nfirst words\nAlpha Two\nsecond words"]
    entries = [OutlineEntry("Alpha", 1, 0), OutlineEntry("Alpha One", 1, 1), OutlineEntry("Alpha Two", 1, 1)]
    nodes = by_title(build_nodes(pages, entries))
    assert len(nodes) == 3
    assert nodes["Alpha"].text == "alpha intro words"
    assert nodes["Alpha"].section_path == "Alpha › Introduction"
    assert nodes["Alpha One"].text == "first words"
    assert nodes["Alpha One"].path == "Alpha › Alpha One"
    assert nodes["Alpha One"].section_path == "Alpha › Alpha One"
    assert nodes["Alpha Two"].text == "second words"
    assert {n.chapter for n in nodes.values()} == {"Alpha"}


def test_node_spans_pages():
    pages = ["Beta\nbeta start", "beta middle", "beta end\nGamma\ngamma words"]
    entries = [OutlineEntry("Beta", 1, 0), OutlineEntry("Gamma", 3, 0)]
    beta = by_title(build_nodes(pages, entries))["Beta"]
    assert (beta.page_start, beta.page_end) == (1, 3)
    assert beta.text == "beta start\nbeta middle\nbeta end"


def test_section_path_rolls_up():
    pages = ["Delta\nd intro\nDelta Sub\nsub words\nDelta Deep\ndeep words"]
    entries = [OutlineEntry("Delta", 1, 0), OutlineEntry("Delta Sub", 1, 1), OutlineEntry("Delta Deep", 1, 2)]
    deep = by_title(build_nodes(pages, entries))["Delta Deep"]
    assert deep.path == "Delta › Delta Sub › Delta Deep"
    assert deep.section_path == "Delta › Delta Sub"


def test_heading_missing_falls_back_to_page_start(caplog):
    pages = ["Epsilon\nepsilon words", "orphan words on page two"]
    entries = [OutlineEntry("Epsilon", 1, 0), OutlineEntry("Vanished Heading", 2, 1)]
    with caplog.at_level(logging.WARNING):
        nodes = by_title(build_nodes(pages, entries))
    assert nodes["Epsilon"].text == "epsilon words"
    assert nodes["Vanished Heading"].text == "orphan words on page two"
    assert nodes["Vanished Heading"].page_start == 2
    assert "Vanished Heading" in caplog.text


def test_skip_titles_dropped():
    pages = ["Zeta\nzeta words", "Index\nterm one, 4\nSymbols\nterm two, 7"]
    entries = [OutlineEntry("Zeta", 1, 0), OutlineEntry("Index", 2, 0), OutlineEntry("Symbols", 2, 1)]
    nodes = build_nodes(pages, entries)
    assert [n.path for n in nodes] == ["Zeta"]
    assert nodes[0].text == "zeta words"


def test_wrapped_title_with_curly_quote_matches():
    pages = ["Eta\neta intro\nThe Writer’s\nLong Title\nbody words"]
    entries = [OutlineEntry("Eta", 1, 0), OutlineEntry("The Writer's Long Title", 1, 1)]
    nodes = by_title(build_nodes(pages, entries))
    assert nodes["Eta"].text == "eta intro"
    assert nodes["The Writer's Long Title"].text == "body words"


def test_heading_missing_after_earlier_heading_on_same_page(caplog):
    pages = ["Alpha\nalpha intro\nAlpha One\nfirst words\nsecond words"]
    entries = [OutlineEntry("Alpha", 1, 0), OutlineEntry("Alpha One", 1, 1), OutlineEntry("Renamed Two", 1, 1)]
    with caplog.at_level(logging.WARNING):
        nodes = by_title(build_nodes(pages, entries))
    assert nodes["Alpha"].text == "alpha intro"
    assert nodes["Renamed Two"].text == "first words\nsecond words"
    assert "Alpha One" not in nodes  # its text went to the fallback node; nothing duplicated
    assert "Renamed Two" in caplog.text


def test_epilogue_kept():
    pages = ["Zeta\nzeta words", "Epilogue\nclosing words"]
    nodes = build_nodes(pages, [OutlineEntry("Zeta", 1, 0), OutlineEntry("Epilogue", 2, 0)])
    assert [n.path for n in nodes] == ["Zeta", "Epilogue"]
