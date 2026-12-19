import asyncio

import pytest

from agents.book_study import ingest, web
from agents.book_study.tests.conftest import source_id
from agents.book_study.tests.test_ingest import fake_embed

PAGE = "---\ntitle: Widget Basics\nurl: https://ex.test/learn/w/basics#top\ncaptured_at: 2026-12-18\n---\n" \
       "intro words\n\n## Gears\ngear words\n\n### Small gears\nsmall words\n\n#### Detail\ndetail words\n"


def test_read_nodes_paths_and_keys(tmp_path):
    (tmp_path / "basics.md").write_text(PAGE)
    nodes = {n.path: n for n in web.read_nodes(tmp_path)}
    assert set(nodes) == {"Widget Basics", "Widget Basics › Gears", "Widget Basics › Gears › Small gears"}
    small = nodes["Widget Basics › Gears › Small gears"]
    assert "detail words" in small.text and small.section_path == "Widget Basics" == small.chapter
    assert small.section_key == small.url == "https://ex.test/learn/w/basics"
    assert small.page_start is None


def test_h1_equal_to_title_not_repeated_and_fences_ignored(tmp_path):
    body = "# Widget Basics\nintro\n\n```\n## not a heading\n```\n\n## Gears\ngear words\n"
    (tmp_path / "a.md").write_text(PAGE.split("intro words")[0] + body)
    assert [n.path for n in web.read_nodes(tmp_path)] == ["Widget Basics", "Widget Basics › Gears"]


def test_missing_url_rejected(tmp_path):
    (tmp_path / "nourl.md").write_text("---\ntitle: Widget Basics\n---\nwords\n")
    with pytest.raises(ValueError, match="nourl.md"):
        web.read_nodes(tmp_path)


def test_ingest_folder_stores_url(conn, tmp_path):
    (tmp_path / "basics.md").write_text(PAGE)
    n = asyncio.run(ingest.ingest(conn, source_id(conn), tmp_path, embed=fake_embed))
    rows = conn.execute("SELECT DISTINCT url, section_key, page_start FROM chunks").fetchall()
    assert n == 3
    assert rows == [("https://ex.test/learn/w/basics", "https://ex.test/learn/w/basics", None)]


def test_malformed_front_matter_rejected(tmp_path):
    (tmp_path / "bad.md").write_text("---\ntitle: a: b\nurl: https://ex.test/x\n---\nwords\n")
    with pytest.raises(ValueError, match="bad.md"):
        web.read_nodes(tmp_path)
