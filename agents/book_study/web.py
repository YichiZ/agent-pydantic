"""Read a folder of captured web pages (Markdown with YAML front matter) into study nodes."""

import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from agents.book_study.ingest import SEP, Node

_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def _front_matter(file: Path) -> tuple[dict, str]:
    text = file.read_text(encoding="utf-8-sig")  # a BOM would hide the opening ---
    parts = re.split(r"^---[ \t]*$\n?", text, maxsplit=2, flags=re.M)
    if len(parts) < 3 or parts[0].strip():
        raise ValueError(f"{file}: no front matter")
    try:
        meta = yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError as e:
        raise ValueError(f"{file}: bad front matter: {e}") from e
    if not isinstance(meta, dict) or not meta.get("url"):
        raise ValueError(f"{file}: front matter has no url")
    return meta, parts[2]


def _page_nodes(file: Path) -> list[Node]:
    meta, body = _front_matter(file)
    url = str(meta["url"])
    key = urlsplit(url)._replace(query="", fragment="").geturl()
    title = str(meta.get("title") or file.stem).strip()

    blocks: list[tuple[list[str], list[str]]] = [([title], [])]  # (heading stack, text lines)
    fenced = False
    for line in body.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        m = None if fenced else _HEADING.match(line)
        if m is None:
            blocks[-1][1].append(line)
            continue
        level, name = len(m.group(1)), m.group(2).strip()
        if level == 1 and name == title:
            continue
        parent = blocks[-1][0]
        blocks.append(([*parent[:max(level, 2) - 1], name], []))  # h1 and h2 sit under the title, h3 under h2

    return [
        Node(path=SEP.join(stack), section_path=title, chapter=title, page_start=None, page_end=None,
             text=text, url=key, section_key=key)
        for stack, lines in blocks
        if (text := "\n".join(lines).strip())
    ]


def read_nodes(folder: Path) -> list[Node]:
    return [node for file in sorted(folder.glob("*.md")) for node in _page_nodes(file)]
