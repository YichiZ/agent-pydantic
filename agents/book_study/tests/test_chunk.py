import tiktoken

from agents.book_study.chunk import chunk_text

ENC = tiktoken.get_encoding("cl100k_base")


def n_tokens(text: str) -> int:
    return len(ENC.encode(text))


def paragraph(i: int, words: int = 60) -> str:
    return f"Para{i} " + " ".join(f"word{i}x{j}" for j in range(words))


def test_short_text_one_chunk():
    assert chunk_text("A short note about kettles.\n\nAnd a second line.") == [
        "A short note about kettles.\n\nAnd a second line."
    ]


def test_chunks_respect_max_tokens():
    huge = " ".join(f"blob{j}" for j in range(3000))  # one paragraph far over the limit
    text = "\n\n".join([paragraph(i) for i in range(30)] + [huge] + [paragraph(i) for i in range(30, 40)])
    chunks = chunk_text(text)
    assert len(chunks) > 5
    assert all(n_tokens(c) <= 500 + 50 for c in chunks)


def test_overlap_carried():
    chunks = chunk_text("\n\n".join(paragraph(i) for i in range(20)))
    assert len(chunks) >= 2
    tail = ENC.decode(ENC.encode(chunks[0])[-50:]).strip()
    assert chunks[1].startswith(tail)


def test_paragraph_boundaries_kept():
    paras = [paragraph(i) for i in range(20)]
    chunks = chunk_text("\n\n".join(paras))
    for prev, chunk in zip(chunks, chunks[1:]):
        tail = ENC.decode(ENC.encode(prev)[-50:]).strip()
        body = chunk[len(tail) :].lstrip()
        assert any(body.startswith(p) for p in paras), body[:40]


def test_empty_text_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("  \n\n \t\n") == []


def test_non_ascii_long_paragraph_not_corrupted():
    text = "“Quoted” — 漢字かな交じり文🙂🧪 " * 400 + "𠀋𡈽𡌛" * 300  # one paragraph, no blank lines
    for chunk in chunk_text(text):
        assert "�" not in chunk
        assert n_tokens(chunk) <= 550
    bodies = chunk_text(text, overlap=0)
    assert "".join("".join(bodies).split()) == "".join(text.split())
