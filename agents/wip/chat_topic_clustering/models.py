from functools import cache
from typing import Literal

from pydantic import BaseModel
from pydantic_ai import Agent, Embedder

from agents.wip.chat_topic_clustering import config

LABEL_INSTRUCTIONS = (
    "You are given sample user messages from one cluster of chat conversations. "
    "Name the shared topic in 5 words or fewer, list the brands mentioned, "
    "and give the overall user sentiment."
)


class ClusterLabel(BaseModel):
    topic: str
    brands: list[str]
    sentiment: Literal["positive", "neutral", "negative", "mixed"]


# Built lazily so importing this module never touches credentials or the network.
@cache
def _embedder() -> Embedder:
    return Embedder(config.EMBED_MODEL)


@cache
def _label_agent() -> Agent[None, ClusterLabel]:
    return Agent(config.LABEL_MODEL, output_type=ClusterLabel, instructions=LABEL_INSTRUCTIONS)


async def embed_texts(texts: list[str]) -> list[list[float]]:
    result = await _embedder().embed_documents(texts)
    return [list(v) for v in result.embeddings]


async def label_cluster(samples: list[str]) -> ClusterLabel:
    result = await _label_agent().run("\n\n".join(samples))
    return result.output
