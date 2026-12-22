import re
import shutil
from pathlib import Path

import pytest

from agents.intake import pdf
from agents.intake.models import load_event
from agents.intake.pdf import pdf_to_event

EVENTS = Path(__file__).parents[1] / 'events'
needs_tesseract = pytest.mark.skipif(not shutil.which('tesseract'), reason='needs tesseract')


@needs_tesseract
def test_reads_each_page_and_keeps_the_event_metadata():
    event, typed = pdf_to_event(EVENTS / 'fax-2026-12-21-0812.pdf'), load_event(EVENTS / 'fax-2026-12-21-0812.json')

    assert event.model_dump(exclude={'pages'}) == typed.model_dump(exclude={'pages'})
    assert [p.page for p in event.pages] == [1, 2, 3]
    order, card, notes = (p.text for p in event.pages)
    assert 'Willard Erdman' in order and '03/05/1982' in order
    assert 'Aetna' in card  # white on a dark banner: lost by tesseract's automatic page modes
    assert 'AET938368902' in card
    assert 'PHYSICAL THERAPY' in notes


@needs_tesseract
@pytest.mark.parametrize('name', sorted(f.stem for f in EVENTS.glob('fax-*.pdf')))
def test_keeps_the_priority_row(name):
    """A single Tesseract pass drops this table row on some faxes; a dropped STAT would look routine."""
    priority = re.search(r'Priority: (\w+)', load_event(EVENTS / f'{name}.json').pages[0].text)[1]

    assert re.search(rf'Priority:?\W+{priority}', pdf_to_event(EVENTS / f'{name}.pdf').pages[0].text)


@needs_tesseract
def test_reads_the_image_not_the_hidden_text_layer():
    page = pdf_to_event(EVENTS / 'fax-2026-12-21-1042.pdf').pages[0].text

    assert 'Stamm' in page
    assert '■' not in page  # the text layer spells the smudged DOB 0■/■1/19■8


def test_pdf_without_event_json(tmp_path):
    file = tmp_path / 'fax-1.pdf'
    shutil.copy(EVENTS / 'fax-2026-12-21-0812.pdf', file)

    with pytest.raises(FileNotFoundError, match='fax-1.json'):
        pdf_to_event(file)


def test_missing_tesseract_says_how_to_install(monkeypatch):
    monkeypatch.setattr(pdf, 'TESSERACT', 'no-such-tesseract')

    with pytest.raises(RuntimeError, match='brew install tesseract'):
        pdf_to_event(EVENTS / 'fax-2026-12-21-0812.pdf')
