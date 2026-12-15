"""Cut a book's page texts into study nodes along its PDF outline."""

import logging
import re
from dataclasses import dataclass

log = logging.getLogger(__name__)

SEP = " › "

# Top-level outline titles that are not study material (compared case-insensitively). Preface and epilogue are kept.
SKIP_TITLES = frozenset({
    "cover", "title page", "copyright", "table of contents", "contents", "index",
    "about the author", "about the authors", "colophon",
})

_QUOTES = {"‘": "'", "’": "'", "“": '"', "”": '"'}
_QUOTE_CLASS = {"'": "['‘’]", '"': '["“”]'}


@dataclass(frozen=True)
class OutlineEntry:
    title: str
    page: int  # 1-based
    depth: int  # 0 = chapter / top level


@dataclass(frozen=True)
class Node:
    path: str
    section_path: str
    chapter: str
    page_start: int
    page_end: int
    text: str


def _title_pattern(title: str) -> re.Pattern:
    """Regex for a heading: any whitespace (incl. line breaks) between words, either quote style, any case."""
    words = title.translate(str.maketrans(_QUOTES)).split()
    parts = ["".join(_QUOTE_CLASS.get(ch, re.escape(ch)) for ch in w) for w in words]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.IGNORECASE)


def _heading_cut(pages: list[str], entry: OutlineEntry, search_from: int) -> tuple[int, int, int]:
    """(page index, cut offset, text-start offset) for the entry's heading on its start page.

    Not found: cut at search_from (page start, or just after the previous heading on the same page)."""
    p = entry.page - 1
    text = pages[p]
    m = _title_pattern(entry.title).search(text, search_from)
    if m is None:
        log.warning("heading %r not found on page %d; cutting at offset %d", entry.title, entry.page, search_from)
        return p, search_from, search_from
    eol = text.find("\n", m.end())
    return p, m.start(), len(text) if eol == -1 else eol + 1


def _slice(pages: list[str], start: tuple[int, int], end: tuple[int, int]) -> tuple[str, int]:
    """Text between two (page, offset) positions, pages joined by newlines, and the 0-based last page used."""
    (sp, so), (ep, eo) = start, end
    if eo == 0 and ep > sp:  # next heading opens a page: this node ends on the page before
        ep, eo = ep - 1, len(pages[ep - 1])
    if sp == ep:
        return pages[sp][so:eo], ep
    return "\n".join([pages[sp][so:], *pages[sp + 1:ep], pages[ep][:eo]]), ep


def build_nodes(pages: list[str], entries: list[OutlineEntry]) -> list[Node]:
    for e in entries:
        if not 1 <= e.page <= len(pages):
            raise ValueError(f"outline entry {e.title!r} points at page {e.page}, book has {len(pages)}")

    cuts = []  # (page index, cut offset, text-start offset) per entry
    for e in entries:
        prev = cuts[-1] if cuts else None
        search_from = prev[2] if prev and prev[0] == e.page - 1 else 0
        cuts.append(_heading_cut(pages, e, search_from))
    ends = [(p, cut) for p, cut, _ in cuts[1:]] + [(len(pages) - 1, len(pages[-1]))]

    nodes, stack, skipping = [], [], False
    for e, (p, _, start), end in zip(entries, cuts, ends):
        stack = stack[:e.depth] + [e.title]
        if e.depth == 0:
            skipping = " ".join(e.title.split()).lower() in SKIP_TITLES
        if skipping:
            continue
        text, last = _slice(pages, (p, start), end)
        text = text.strip()
        if not text:
            continue
        chapter = stack[0]
        nodes.append(Node(
            path=SEP.join(stack),
            section_path=f"{chapter}{SEP}Introduction" if e.depth == 0 else SEP.join(stack[:2]),
            chapter=chapter,
            page_start=e.page,
            page_end=last + 1,
            text=text,
        ))
    return nodes
