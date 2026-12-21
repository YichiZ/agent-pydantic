"""The referral event: one fax or email, its pages already turned into text."""

from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

FORBID_EXTRA = ConfigDict(extra='forbid')


class Page(BaseModel):
    model_config = FORBID_EXTRA

    page: int = Field(ge=1)
    text: str


class Sender(BaseModel):
    model_config = FORBID_EXTRA

    fax: str | None = None
    email: str | None = None


class Event(BaseModel):
    model_config = FORBID_EXTRA

    event_id: str = Field(min_length=1)
    source: Literal['fax', 'email']
    received_at: AwareDatetime
    sender: Sender
    recipient: str
    pages: list[Page] = Field(min_length=1)


def load_event(path: Path) -> Event:
    return Event.model_validate_json(path.read_text())
