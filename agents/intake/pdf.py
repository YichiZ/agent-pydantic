"""Turn a faxed or emailed PDF into a referral event: draw each page, read it with Tesseract. Also draws a page as PNG
for the viewer."""

import hashlib
import re
import struct
import subprocess
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from zoneinfo import ZoneInfo

import numpy as np
import pypdfium2

from agents.intake.models import Event, Page, Word, load_metadata

TESSERACT = 'tesseract'
TIMEOUT_SECONDS = 60
# Each page is read twice, as (dpi, page mode), because each mode silently drops different lines: 6 loses rows of a
# ruled table (such as "Priority: STAT"), 4 loses white-on-dark text (the payer on an insurance card).
READINGS = ((200, 4), (300, 6))
DPIS = tuple(dpi for dpi, _mode in READINGS)
SEPARATOR = '\n--- same page, second OCR reading ---\n'
ORIENTATION_MODE = 0
WORD_LEVEL = '5'  # Tesseract's TSV also has rows for blocks, paragraphs and lines
# A page is legible if this share of its words are sure: 3 or more letters or digits, and Tesseract's confidence of at
# least 80. On the sample faxes it is 0.59 or more upright, and 0.10 or less sideways or upside down.
LEGIBLE_SHARE = 1 / 3
SURE = 80
PNG_DPI = 130
CLINIC_TIME = ZoneInfo('America/New_York')
PDFIUM = RLock()  # pdfium is not thread-safe, and the servers draw pages in threads. Tesseract needs no lock.


def parse_rows(tsv: str) -> list[list[str]]:
    """The words in Tesseract's TSV: level, five numbers, left, top, width, height, confidence, text."""
    rows = [line.split('\t', 11) for line in tsv.split('\n')]
    return [row for row in rows if row[0] == WORD_LEVEL and row[11].strip()]


def parse_words(tsv: str, width: int, height: int, reading: int, turns: int) -> list[Word]:
    """The words, with boxes on the page as it was sent, which is the image staff see."""
    return [Word(text=row[11], reading=reading, box=turn_back(
                (round(x / width, 4), round(y / height, 4), round((x + w) / width, 4), round((y + h) / height, 4)),
                turns))
            for row in parse_rows(tsv)
            for x, y, w, h in [map(int, row[6:10])]]


def turn_back(box: tuple[float, float, float, float], turns: int) -> tuple[float, float, float, float]:
    """Where the box was before the page was turned clockwise by this many quarter turns."""
    for _ in range(turns):
        x0, y0, x1, y1 = box
        box = y0, round(1 - x1, 4), y1, round(1 - x0, 4)
    return box


def legible(tsv: str) -> bool:
    rows = parse_rows(tsv)
    sure = [row for row in rows if float(row[10]) >= SURE and sum(map(str.isalnum, row[11])) >= 3]
    return len(sure) > LEGIBLE_SHARE * len(rows)


def tesseract(pixels: np.ndarray, out: str, dpi: int, mode: int, *formats: str) -> subprocess.CompletedProcess:
    height, width = pixels.shape
    pgm = b'P5 %d %d 255\n' % (width, height) + pixels.tobytes()
    command = [TESSERACT, 'stdin', out, '--psm', str(mode), '--dpi', str(dpi), *formats]
    try:
        return subprocess.run(command, input=pgm, capture_output=True, timeout=TIMEOUT_SECONDS)
    except FileNotFoundError as e:
        raise RuntimeError('reading PDFs needs Tesseract: brew install tesseract') from e


def ocr(pixels: np.ndarray, reading: int) -> tuple[str, str]:
    """The text in the page's image, and the TSV with each word's box. Never the PDF's own text layer: a real fax has
    none."""
    with TemporaryDirectory() as folder:
        out = Path(folder) / 'out'
        done = tesseract(pixels, str(out), *READINGS[reading], 'txt', 'tsv')
        if done.returncode:
            raise RuntimeError(f'tesseract failed: {done.stderr.decode(errors="replace").strip()}')
        text, tsv = (out.with_suffix(suffix).read_bytes().decode() for suffix in ('.txt', '.tsv'))
    return text, tsv


def turns_needed(pixels: np.ndarray) -> int:
    """How many quarter turns clockwise put the page upright. 0 if Tesseract can't tell, as on a page with little
    text."""
    done = tesseract(pixels, 'stdout', DPIS[0], ORIENTATION_MODE)
    found = re.search(rb'Rotate: (\d+)', done.stdout)
    return int(found[1]) // 90 if found else 0


def read_page(drawings: list[np.ndarray], number: int) -> Page:
    """The page's text and words, from its drawings at `DPIS`. A page sent sideways or upside down is turned first, if
    that makes it legible."""
    turns, first = 0, ocr(drawings[0], 0)
    if not legible(first[1]) and (needed := turns_needed(drawings[0])):
        turned = ocr(np.rot90(drawings[0], -needed), 0)
        if legible(turned[1]):
            turns, first = needed, turned
    readings = [first, *(ocr(np.rot90(drawings[n], -turns), n) for n in range(1, len(READINGS)))]
    words = []
    for n, (_text, tsv) in enumerate(readings):
        height, width = np.rot90(drawings[n], -turns).shape
        words += parse_words(tsv, width, height, n, turns)
    return Page(page=number, text=SEPARATOR.join(text for text, _tsv in readings), words=words)


def load_event(path: Path) -> Event:
    """The event from its two files, named by either one: pages from the PDF, sender and received time from the JSON
    of the same name, until a fax or email webhook supplies them."""
    if path.suffix.lower() not in ('.json', '.pdf'):
        raise ValueError(f'{path.name} is not a .json or .pdf file')
    metadata, pdf = path.with_suffix('.json'), path.with_suffix('.pdf')
    if not metadata.exists():
        raise FileNotFoundError(f'{metadata.name} (sender and received time) must be next to {pdf.name}')
    if not pdf.exists():
        raise FileNotFoundError(f'{pdf.name} (the pages) must be next to {metadata.name}')
    fields = load_metadata(metadata).model_dump()  # before the slow OCR, so a bad file fails fast
    # In the clinic's time, because its date decides coverage: 01:30 UTC on January 1 is still December 31 there.
    fields['received_at'] = fields['received_at'].astimezone(CLINIC_TIME)
    data, pages = pdf.read_bytes(), []
    while drawings := draw_page(data, len(pages) + 1, *DPIS):  # one page at a time: a page takes 12 MB
        pages.append(read_page(drawings, len(pages) + 1))
    return Event(**fields, pages=pages)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


def png(pixels: np.ndarray) -> bytes:
    """An 8-bit grayscale PNG. Written by hand because pypdfium2 needs Pillow for it, which isn't installed."""
    height, width = pixels.shape
    rows = np.pad(pixels, ((0, 0), (1, 0)))  # each row starts with its filter type: 0, none
    header = struct.pack('>IIBBBBB', width, height, 8, 0, 0, 0, 0)  # 8 bits, grayscale, defaults
    return (b'\x89PNG\r\n\x1a\n' + _png_chunk(b'IHDR', header) + _png_chunk(b'IDAT', zlib.compress(rows.tobytes()))
            + _png_chunk(b'IEND', b''))


def _draw(pdf: bytes, number: int, *dpis: int) -> list[np.ndarray] | None:
    with pypdfium2.PdfDocument(pdf) as document:
        document.init_forms()  # before any page is opened, or the values typed into a form are not drawn
        if not 1 <= number <= len(document):
            return None
        page = document[number - 1]
        drawings = [page.render(scale=dpi / 72, grayscale=True).to_numpy() for dpi in dpis]
        return [pixels.reshape(pixels.shape[:2]).copy() for pixels in drawings]  # copied out of pdfium's memory


def draw_page(pdf: bytes, number: int, *dpis: int) -> list[np.ndarray] | None:
    """The page in grayscale at each resolution, or None if the PDF has no such page."""
    with PDFIUM:  # around a whole call, so pdfium's objects are also freed inside the lock
        return _draw(pdf, number, *dpis)


def page_png(pdf: bytes, number: int) -> bytes | None:
    """The page as a PNG, as it was sent, or None if the PDF has no such page."""
    drawings = draw_page(pdf, number, PNG_DPI)
    return png(drawings[0]) if drawings else None
