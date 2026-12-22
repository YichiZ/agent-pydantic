import json

import pytest
from pydantic import ValidationError

from agents.intake.models import Event, load_metadata

EXAMPLE = {
    'event_id': 'fax-2026-12-21-0812', 'source': 'fax', 'received_at': '2026-12-21T08:12:00-05:00',
    'sender': {'fax': '+1-555-0142', 'email': None}, 'recipient': 'Northside Imaging',
    'pages': [{'page': 1, 'text': 'REFERRAL ORDER\nPatient: Maria Garcia  DOB: 04/07/1961 ...'},
              {'page': 2, 'text': '...'}],
}


def test_example_event_parses():
    event = Event.model_validate(EXAMPLE)
    assert event.source == 'fax'
    assert event.sender.fax == '+1-555-0142'
    assert event.received_at.utcoffset() is not None
    assert [page.page for page in event.pages] == [1, 2]


def test_rejects_empty_pages():
    with pytest.raises(ValidationError):
        Event.model_validate({**EXAMPLE, 'pages': []})


def test_rejects_naive_received_at():
    with pytest.raises(ValidationError):
        Event.model_validate({**EXAMPLE, 'received_at': '2026-12-21T08:12:00'})


def test_rejects_unknown_field():
    with pytest.raises(ValidationError):
        Event.model_validate({**EXAMPLE, 'priority': 'urgent'})


def test_event_json_is_metadata_only(tmp_path):
    path = tmp_path / 'event.json'
    path.write_text(json.dumps({k: v for k, v in EXAMPLE.items() if k != 'pages'}))
    assert load_metadata(path).event_id == 'fax-2026-12-21-0812'

    path.write_text(json.dumps(EXAMPLE))  # typed text must not slip past OCR
    with pytest.raises(ValidationError, match='pages'):
        load_metadata(path)
