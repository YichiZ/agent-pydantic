"""Split a node's text into overlapping, paragraph-aligned chunks for embedding."""

import re
from functools import cache

import tiktoken


@cache
def _encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")  # text-embedding-3-small's tokenizer


def _pieces(text: str, max_tokens: int) -> list[list[int]]:
    """Paragraphs as token lists; a paragraph over max_tokens becomes several max_tokens windows."""
    enc = _encoding()
    pieces = []
    for para in re.split(r"\n\s*\n", text):
        tokens = enc.encode(para.strip(), disallowed_special=())
        pieces.extend(tokens[i : i + max_tokens] for i in range(0, len(tokens), max_tokens))
    return pieces


def chunk_text(text: str, max_tokens: int = 500, overlap: int = 50) -> list[str]:
    """Pack whole paragraphs into chunks of at most max_tokens; each later chunk starts with the
    last `overlap` tokens of the previous chunk."""
    enc = _encoding()
    sep = enc.encode("\n\n")
    bodies: list[list[int]] = []
    for piece in _pieces(text, max_tokens):
        if bodies and len(bodies[-1]) + len(sep) + len(piece) <= max_tokens:
            bodies[-1] = bodies[-1] + sep + piece
        else:
            bodies.append(piece)

    chunks: list[str] = []
    for body in bodies:
        chunk = enc.decode(body).strip()
        if chunks and overlap > 0:
            chunk = _with_tail(chunks[-1], chunk, max_tokens + overlap, overlap)
        chunks.append(chunk)
    return chunks


def _with_tail(prev: str, body: str, limit: int, overlap: int) -> str:
    """Prefix body with the last `overlap` tokens of prev, trimmed from the front while
    re-tokenizing across the mid-word seams pushes the chunk past `limit`."""
    enc = _encoding()
    tail = enc.encode(prev, disallowed_special=())[-overlap:]
    while True:
        chunk = f"{enc.decode(tail).strip()} {body}".strip()
        if not tail or len(enc.encode(chunk, disallowed_special=())) <= limit:
            return chunk
        tail = tail[1:]
