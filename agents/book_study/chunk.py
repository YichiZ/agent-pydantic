"""Split a node's text into overlapping, paragraph-aligned chunks for embedding."""

import re
from collections.abc import Callable
from functools import cache

import tiktoken


@cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")  # text-embedding-3-small's tokenizer


def _n_tokens(text: str) -> int:
    return len(_encoding().encode(text, disallowed_special=()))


def _last_true(lo: int, hi: int, ok: Callable[[int], bool]) -> int:
    """Largest i in [lo, hi] with ok(i), given ok is true up to some point and false after; lo must be ok."""
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if ok(mid) else (lo, mid - 1)
    return lo


def _split_long(para: str, max_tokens: int) -> list[str]:
    """Cut a paragraph into pieces of at most max_tokens, at whitespace when possible, never mid-character."""
    pieces = []
    while _n_tokens(para) > max_tokens:
        end = _last_true(1, len(para), lambda i: _n_tokens(para[:i]) <= max_tokens)
        space = para.rfind(" ", 0, end + 1)
        end = space if space > 0 else end
        pieces.append(para[:end].strip())
        para = para[end:].strip()
    return [*pieces, para] if para else pieces


def _tail(text: str, overlap: int) -> str:
    """Longest suffix of text with at most `overlap` tokens, cut on a character boundary."""
    start = len(text) - _last_true(0, len(text), lambda n: _n_tokens(text[len(text) - n :]) <= overlap)
    return text[start:].strip()


def chunk_text(text: str, max_tokens: int = 500, overlap: int = 50) -> list[str]:
    """Pack whole paragraphs into chunks of at most max_tokens; each later chunk starts with the
    last `overlap` tokens of the previous chunk."""
    bodies: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        for piece in _split_long(para.strip(), max_tokens):
            joined = f"{bodies[-1]}\n\n{piece}" if bodies else ""
            if bodies and _n_tokens(joined) <= max_tokens:
                bodies[-1] = joined
            else:
                bodies.append(piece)

    chunks: list[str] = []
    for body in bodies:
        tail = _tail(chunks[-1], overlap) if chunks and overlap > 0 else ""
        while tail and _n_tokens(f"{tail} {body}") > max_tokens + overlap:
            tail = tail[1:]  # ponytail: char-by-char trim, only hit when seams re-tokenize longer
        chunks.append(f"{tail} {body}".strip())
    return chunks
