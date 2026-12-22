"""Turn a faxed or emailed PDF into a referral event: draw each page, read it with Tesseract."""

import subprocess
from pathlib import Path

import pypdfium2

from agents.intake.models import Event, Page, load_event

TESSERACT = 'tesseract'
TIMEOUT_SECONDS = 60
# Each page is read twice, as (dpi, page mode), because each mode silently drops different lines: 6 loses rows of a
# ruled table (such as "Priority: STAT"), 4 loses white-on-dark text (the payer on an insurance card).
READINGS = ((200, 4), (300, 6))
SEPARATOR = '\n--- same page, second OCR reading ---\n'


def ocr(page: pypdfium2.PdfPage, dpi: int, mode: int) -> str:
    """The text in the page's image. Never the PDF's own text layer: a real fax has none."""
    pixels = page.render(scale=dpi / 72, grayscale=True).to_numpy()
    height, width = pixels.shape[:2]
    pgm = b'P5 %d %d 255\n' % (width, height) + pixels.tobytes()
    command = [TESSERACT, 'stdin', 'stdout', '--psm', str(mode), '--dpi', str(dpi)]
    try:
        done = subprocess.run(command, input=pgm, capture_output=True, timeout=TIMEOUT_SECONDS)
    except FileNotFoundError as e:
        raise RuntimeError('reading PDFs needs Tesseract: brew install tesseract') from e
    if done.returncode:
        raise RuntimeError(f'tesseract failed: {done.stderr.decode(errors="replace").strip()}')
    return done.stdout.decode()


def read_page(page: pypdfium2.PdfPage) -> str:
    return SEPARATOR.join(ocr(page, dpi, mode) for dpi, mode in READINGS)


def pdf_to_event(path: Path) -> Event:
    """Pages from the PDF; sender and received time from the event JSON of the same name, until a fax or email
    webhook supplies them."""
    metadata = path.with_suffix('.json')
    if not metadata.exists():
        raise FileNotFoundError(f'{metadata.name} (sender and received time) must be next to {path.name}')
    with pypdfium2.PdfDocument(path) as document:
        pages = [Page(page=n, text=read_page(page)) for n, page in enumerate(document, start=1)]
    return load_event(metadata).model_copy(update={'pages': pages})
