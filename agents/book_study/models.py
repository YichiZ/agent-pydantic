from functools import cache

from pydantic_ai import Embedder

from agents.book_study import config


# Built lazily so importing this module never touches credentials or the network.
@cache
def _embedder() -> Embedder:
    return Embedder(config.EMBED_MODEL)


async def embed_documents(texts: list[str]) -> list[list[float]]:
    result = await _embedder().embed_documents(texts)
    return [list(v) for v in result.embeddings]


async def embed_query(text: str) -> list[float]:
    result = await _embedder().embed_query(text)
    return list(result.embeddings[0])
