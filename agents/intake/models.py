"""The referral event: one fax or email. Its metadata comes from a JSON file, its pages from OCR of the PDF."""

import re
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

FORBID_EXTRA = ConfigDict(extra='forbid')
OUTCOMES = ('READY', 'NEEDS REVIEW', 'MISSING DOCUMENTS')
# The title ends ' — <OUTCOME>' or ' — <OUTCOME>: <action>'; em dash, en dash or hyphen.
TITLE_ENDING = re.compile(rf' [—–-] ({"|".join(OUTCOMES)})(?::.*)?$')


class Word(BaseModel):
    model_config = FORBID_EXTRA

    text: str
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 as fractions of the page, origin top left
    reading: int  # which OCR reading of the page saw it: 0 or 1


class Page(BaseModel):
    model_config = FORBID_EXTRA

    page: int = Field(ge=1)
    text: str
    words: list[Word] = []  # for the viewer's highlights; the agent sees only the text


class Sender(BaseModel):
    model_config = FORBID_EXTRA

    fax: str | None = None
    email: str | None = None


class Metadata(BaseModel):
    """What the event JSON holds. It refuses `pages`: page text comes only from OCR."""
    model_config = FORBID_EXTRA

    event_id: str = Field(min_length=1)
    source: Literal['fax', 'email']
    received_at: AwareDatetime
    sender: Sender
    recipient: str


class Event(Metadata):
    pages: list[Page] = Field(min_length=1)


def load_metadata(path: Path) -> Metadata:
    return Metadata.model_validate_json(path.read_text())
