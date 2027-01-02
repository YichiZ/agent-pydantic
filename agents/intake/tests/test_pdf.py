import json
import re
import shutil
import subprocess
from pathlib import Path

import pypdf
import pytest
from pypdf import generic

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


def read(file: Path, number: int) -> pdf.Page:
    return pdf.read_page(pdf.draw_page(file.read_bytes(), number, *pdf.DPIS), number)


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
    text = read(EVENTS / f'fax-2026-12-21-{time}.pdf', number).text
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


def write_form(file: Path, values: list[str]) -> None:
    """A page whose only content is text fields, with values but no drawn appearance, as many form fillers save them."""
    name, text, number = generic.NameObject, generic.TextStringObject, generic.NumberObject
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = generic.DictionaryObject({
        name('/Type'): name('/Font'), name('/Subtype'): name('/Type1'), name('/BaseFont'): name('/Helvetica')})
    fields = generic.ArrayObject(writer._add_object(generic.DictionaryObject({
        name('/Type'): name('/Annot'), name('/Subtype'): name('/Widget'), name('/FT'): name('/Tx'),
        name('/T'): text(f'field{i}'), name('/V'): text(value), name('/F'): number(4),
        name('/DA'): text('/Helv 24 Tf 0 g'),
        name('/Rect'): generic.ArrayObject(map(number, (100, 600 - 100 * i, 500, 650 - 100 * i))),
    })) for i, value in enumerate(values))
    page[name('/Annots')] = fields
    writer._root_object[name('/AcroForm')] = generic.DictionaryObject({
        name('/Fields'): fields, name('/NeedAppearances'): generic.BooleanObject(True),
        name('/DR'): generic.DictionaryObject({name('/Font'): generic.DictionaryObject({name('/Helv'): font})})})
    writer.write(file)


@needs_tesseract
def test_values_typed_into_a_form_are_read_and_shown(tmp_path):
    file = tmp_path / 'form.pdf'
    write_form(file, ['Priority: STAT', 'Maria Garcia'])

    text = read(file, 1).text
    image = pdf.page_png(file.read_bytes(), 1)
    shown = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '6'], input=image, capture_output=True).stdout

    for seen in (*text.split(pdf.SEPARATOR), shown.decode()):
        assert 'STAT' in seen and 'Maria Garcia' in seen


def turned(tmp_path: Path, degrees: int) -> Path:
    page = pypdf.PdfReader(EVENTS / 'fax-2026-12-21-1003.pdf').pages[0]
    writer = pypdf.PdfWriter()
    writer.add_page(page.rotate(degrees))
    writer.write(tmp_path / 'turned.pdf')
    return tmp_path / 'turned.pdf'


@needs_tesseract
@pytest.mark.parametrize('degrees', [90, 180, 270])
def test_a_turned_page_is_read_upright_with_boxes_on_the_page_as_sent(tmp_path, degrees):
    upright, page = read(EVENTS / 'fax-2026-12-21-1003.pdf', 1), read(turned(tmp_path, degrees), 1)

    assert re.search(r'Priority:?\W+STAT', page.text)
    for reading in (0, 1):
        x0, y0, x1, y1 = next(w.box for w in upright.words if w.reading == reading and w.text == 'STAT')
        expected = {90: (1 - y1, x0, 1 - y0, x1), 180: (1 - x1, 1 - y1, 1 - x0, 1 - y0), 270: (y0, 1 - x1, y1, 1 - x0)}
        box = next(w.box for w in page.words if w.reading == reading and w.text == 'STAT')
        assert box == pytest.approx(expected[degrees], abs=0.01)


@needs_tesseract
def test_a_page_with_too_little_text_to_tell_is_kept(tmp_path):
    writer = pypdf.PdfWriter()
    writer.add_blank_page(612, 792)
    writer.write(tmp_path / 'blank.pdf')

    assert read(tmp_path / 'blank.pdf', 1).words == []


@needs_tesseract
@pytest.mark.parametrize('received', ['2027-01-01T01:30:00Z', '2026-12-31T20:30:00-05:00'])
def test_the_received_time_is_the_clinics(tmp_path, received):
    """An evening fax belongs to that day, not to the next one, which can be a new year's coverage."""
    shutil.copy(EVENTS / 'fax-2026-12-21-0812.pdf', tmp_path / 'fax.pdf')
    fields = json.loads((EVENTS / 'fax-2026-12-21-0812.json').read_text())
    (tmp_path / 'fax.json').write_text(json.dumps(fields | {'received_at': received}))

    event = load_event(tmp_path / 'fax.pdf')

    assert event.received_at.isoformat() == '2026-12-31T20:30:00-05:00'
    stored = pdf.Event.model_validate(event.model_dump(mode='json'))
    assert stored.received_at.isoformat() == '2026-12-31T20:30:00-05:00'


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
