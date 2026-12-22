"""Turn a faxed or emailed PDF into a referral event: draw each page, read it with Tesseract. Also draws a page as PNG
for the viewer."""

import hashlib
import struct
import subprocess
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

import numpy as np
import pypdfium2

from agents.intake.models import Event, Page, Word, load_metadata

TESSERACT = 'tesseract'
TIMEOUT_SECONDS = 60
# Each page is read twice, as (dpi, page mode), because each mode silently drops different lines: 6 loses rows of a
# ruled table (such as "Priority: STAT"), 4 loses white-on-dark text (the payer on an insurance card).
READINGS = ((200, 4), (300, 6))
SEPARATOR = '\n--- same page, second OCR reading ---\n'
WORD_LEVEL = '5'  # Tesseract's TSV also has rows for blocks, paragraphs and lines
PNG_DPI = 130
PDFIUM = Lock()  # pdfium is not thread-safe, and the server draws pages in threads


def parse_words(tsv: str, width: int, height: int, reading: int) -> list[Word]:
    """The words in Tesseract's TSV: level, five numbers, left, top, width, height, confidence, text."""
    rows = [line.split('\t', 11) for line in tsv.split('\n')]
    return [Word(text=row[11], reading=reading, box=(
                round(x / width, 4), round(y / height, 4), round((x + w) / width, 4), round((y + h) / height, 4)))
            for row in rows if row[0] == WORD_LEVEL and row[11].strip()
            for x, y, w, h in [map(int, row[6:10])]]


def ocr(page: pypdfium2.PdfPage, reading: int) -> tuple[str, list[Word]]:
    """The text in the page's image and each word's box. Never the PDF's own text layer: a real fax has none."""
    dpi, mode = READINGS[reading]
    pixels = page.render(scale=dpi / 72, grayscale=True).to_numpy()
    height, width = pixels.shape[:2]
    pgm = b'P5 %d %d 255\n' % (width, height) + pixels.tobytes()
    with TemporaryDirectory() as folder:
        out = Path(folder) / 'out'
        command = [TESSERACT, 'stdin', str(out), '--psm', str(mode), '--dpi', str(dpi), 'txt', 'tsv']
        try:
            done = subprocess.run(command, input=pgm, capture_output=True, timeout=TIMEOUT_SECONDS)
        except FileNotFoundError as e:
            raise RuntimeError('reading PDFs needs Tesseract: brew install tesseract') from e
        if done.returncode:
            raise RuntimeError(f'tesseract failed: {done.stderr.decode(errors="replace").strip()}')
        text, tsv = (out.with_suffix(suffix).read_bytes().decode() for suffix in ('.txt', '.tsv'))
    return text, parse_words(tsv, width, height, reading)


def read_page(page: pypdfium2.PdfPage, number: int) -> Page:
    texts, words = zip(*(ocr(page, reading) for reading in range(len(READINGS))))
    return Page(page=number, text=SEPARATOR.join(texts), words=[word for reading in words for word in reading])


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
    with pypdfium2.PdfDocument(pdf) as document:
        return Event(**fields, pages=[read_page(page, n) for n, page in enumerate(document, start=1)])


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


def _draw(pdf: bytes, number: int) -> bytes | None:
    with pypdfium2.PdfDocument(pdf) as document:
        if not 1 <= number <= len(document):
            return None
        pixels = document[number - 1].render(scale=PNG_DPI / 72, grayscale=True).to_numpy()
        return png(pixels.reshape(pixels.shape[:2]))


def page_png(pdf: bytes, number: int) -> bytes | None:
    """The page as a PNG, or None if the PDF has no such page."""
    with PDFIUM:  # around a whole call, so pdfium's objects are also freed inside the lock
        return _draw(pdf, number)
