"""What the agent returns: a cited `Answer` for chat and a `Draft` for the review queue."""
from typing import Literal

from pydantic import BaseModel


class Claim(BaseModel, frozen=True):
    """One statement in an answer, with the ids of the records it rests on."""
    text: str
    source_ids: list[str]


class Answer(BaseModel, frozen=True):
    """The reply to a question: the prose, the claims it makes with their sources, and whether it abstained."""
    text: str
    claims: list[Claim]
    abstained: bool = False


class Draft(BaseModel, frozen=True):
    """A write-up waiting in the review queue. Nothing is ever sent."""
    kind: Literal['call_recap']
    subject_id: str
    body: str
    source_ids: list[str]
