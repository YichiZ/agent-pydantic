"""A PDF's page texts and bookmarks. The indexer runs this file in a subprocess (`python -I pdf_parse.py PATH`, with an
empty environment and a time limit), so a malformed or huge PDF can't stall the server or reach its secrets. It
imports only pypdf and prints one JSON object: {"pages": [text], "outline": [[title, page, depth]]} or
{"error": "too_many_pages" | "unreadable"}.
"""

import json
import logging
import sys

import pypdf

MAX_PAGES = 2000
log = logging.getLogger(__name__)


class TooManyPages(ValueError):
    pass


def extract(path, max_pages: int | None = None) -> tuple[list[str], list[tuple[str, int, int]]]:
    """(page texts, bookmarks as (title, 1-based page, depth)). Postgres text rejects NUL, so it is dropped."""
    reader = pypdf.PdfReader(path)
    if max_pages is not None and len(reader.pages) > max_pages:
        raise TooManyPages(f"{len(reader.pages)} pages")
    pages = [(page.extract_text() or "").replace("\x00", "") for page in reader.pages]
    entries: list[tuple[str, int, int]] = []

    def walk(items: list, depth: int) -> None:
        for item in items:
            if isinstance(item, list):  # children of the preceding entry
                walk(item, depth + 1)
            elif (page := reader.get_destination_page_number(item)) is None:
                log.warning("bookmark %r has no destination page; skipping it", item.title)
            else:
                entries.append((item.title, page + 1, depth))

    walk(reader.outline, 0)
    return pages, entries


def main(argv: list[str]) -> None:
    try:
        pages, outline = extract(argv[1], MAX_PAGES)
        out = {"pages": pages, "outline": outline}
    except TooManyPages:
        out = {"error": "too_many_pages"}
    except Exception:  # anything pypdf raises on a broken file
        out = {"error": "unreadable"}
    json.dump(out, sys.stdout)


if __name__ == "__main__":
    main(sys.argv)
