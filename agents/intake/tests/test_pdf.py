import re
import shutil
from pathlib import Path

import pypdf
import pypdfium2
import pytest

from agents.intake import pdf
from agents.intake.pdf import load_event

EVENTS = Path(__file__).parents[1] / 'events'
PDFS = sorted(EVENTS.glob('*.pdf'))
# The page with each fax's order, and its priority; the emails have no priority row.
PRIORITIES = {'0812': (1, 'Routine'), '0921': (1, 'Routine'), '0947': (1, 'Routine'), '1003': (1, 'STAT'),
              '1042': (1, 'Routine'), '1126': (1, 'Routine'), '1149': (1, 'Routine'), '1233': (1, 'Routine'),
              '1423': (1, 'Routine'), '1449': (1, 'Routine'), '1515': (1, 'Routine'), '1528': (2, 'Routine'),
              '1554': (1, 'Routine'), '1620': (1, 'Routine'), '1646': (1, 'Routine'), '1712': (1, 'Routine'),
              '1804': (2, 'Routine'), '1830': (2, 'Routine'), '1922': (2, 'Routine'),
              '1935': (1, 'Routine'), '1948': (1, 'Routine'), '2001': (1, 'Routine'), '2027': (1, 'Routine'),
              '2053': (1, 'Routine'), '2106': (1, 'Routine'), '2119': (1, 'Routine'),
              '2132': (1, 'Routine'), '2145': (1, 'Routine'), '2158': (1, 'Routine'), '2211': (1, 'Routine')}
needs_tesseract = pytest.mark.skipif(not shutil.which('tesseract'), reason='needs tesseract')


@needs_tesseract
@pytest.mark.parametrize('suffix', ['.json', '.pdf'])
def test_reads_each_page_and_the_metadata_from_either_file(suffix):
    event = load_event(EVENTS / f'fax-2026-12-21-0812{suffix}')

    assert (event.event_id, event.source, event.sender.fax) == ('fax-2026-12-21-0812', 'fax', '+1-555-0142')
    assert [p.page for p in event.pages] == [1, 2, 3]
    order, card, notes = (p.text for p in event.pages)
    assert 'Willard Erdman' in order and '03/05/1982' in order
    assert 'Aetna' in card  # white on a dark banner: lost by tesseract's automatic page modes
    assert 'AET938368902' in card
    assert 'PHYSICAL THERAPY' in notes


@needs_tesseract
@pytest.mark.parametrize(('time', 'order'), PRIORITIES.items())
def test_keeps_the_priority_row(time, order):
    """A single Tesseract pass drops this table row on some faxes; a dropped STAT would look routine."""
    number, priority = order
    with pypdfium2.PdfDocument(EVENTS / f'fax-2026-12-21-{time}.pdf') as document:
        text = pdf.read_page(document[number - 1], number).text
    assert re.search(rf'Priority:?\W+{priority}', text)


def test_every_fax_has_an_expected_priority():
    assert {f'fax-2026-12-21-{time}' for time in PRIORITIES} == {f.stem for f in PDFS if f.stem.startswith('fax-')}


@pytest.mark.parametrize('file', PDFS, ids=lambda file: file.stem)
def test_no_pdf_has_a_text_layer(file):
    """A real fax is only an image, so OCR is the only way to its text."""
    assert ''.join(page.extract_text() for page in pypdf.PdfReader(file).pages).strip() == ''


@needs_tesseract
def test_each_word_has_its_box():
    page = load_event(EVENTS / 'fax-2026-12-21-0812.pdf').pages[0]

    assert {word.reading for word in page.words} == {0, 1}
    first, second = page.text.split(pdf.SEPARATOR)
    for reading, text in enumerate((first, second)):
        assert [w.text for w in page.words if w.reading == reading] == text.split()
    assert all(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1 for x0, y0, x1, y1 in (w.box for w in page.words))
    boxes = [w.box for w in page.words if w.text == '03/05/1982']
    assert len(boxes) == 2
    assert boxes[0] == pytest.approx(boxes[1], abs=0.01)  # the same place at both resolutions


def test_pdf_without_event_json(tmp_path):
    file = tmp_path / 'fax-1.pdf'
    shutil.copy(EVENTS / 'fax-2026-12-21-0812.pdf', file)

    with pytest.raises(FileNotFoundError, match='fax-1.json'):
        load_event(file)


def test_event_json_without_pdf(tmp_path):
    file = tmp_path / 'fax-1.json'
    shutil.copy(EVENTS / 'fax-2026-12-21-0812.json', file)

    with pytest.raises(FileNotFoundError, match='fax-1.pdf'):
        load_event(file)


def test_other_file_types_are_refused():
    with pytest.raises(ValueError, match='not a .json or .pdf'):
        load_event(EVENTS / 'fax-2026-12-21-0812.md')


def test_missing_tesseract_says_how_to_install(monkeypatch):
    monkeypatch.setattr(pdf, 'TESSERACT', 'no-such-tesseract')

    with pytest.raises(RuntimeError, match='brew install tesseract'):
        load_event(EVENTS / 'fax-2026-12-21-0812.pdf')
