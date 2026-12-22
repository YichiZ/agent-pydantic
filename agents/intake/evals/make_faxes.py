"""Draw each case in cases.yaml as an image-only fax, `faxes/<event_id>.pdf`, with its event JSON next to it.

Run after editing a case: `uv run python -m agents.intake.evals.make_faxes` (needs `playwright install chromium`).
"""

import hashlib
import json
import zlib
from html import escape
from pathlib import Path

import numpy as np
import pypdfium2
import yaml
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
FAXES = HERE / 'faxes'
DIGESTS = HERE / 'faxes.sha256.json'  # what each fax was drawn from, so a test can tell when one is stale
DPI = 200  # a fine-resolution fax: 200 dpi, black or white
STYLE = """@page { size: letter; margin: 0.5in } body { font: 12.5pt/1.75 Arial }
.fax { font: 10pt Courier; border-bottom: 1px solid; display: flex; justify-content: space-between }
h1 { font-size: 17pt; margin: 0.4in 0 0.2in } p { white-space: pre-wrap; margin: 0 } section { break-after: page; position: relative }"""


def digest(case: dict) -> str:
    return hashlib.sha256(html(case).encode()).hexdigest()


def html(case: dict) -> str:
    """A page's first line is its heading. A page that starts with `<` is HTML, for a stamp or a crossed-out line."""
    sections = []
    for n, page in enumerate(case['pages'], start=1):
        heading, _, body = page.strip().partition('\n')
        content = page if page.startswith('<') else f'<h1>{escape(heading)}</h1><p>{escape(body)}</p>'
        time = f'{case["event_id"][-4:-2]}:{case["event_id"][-2:]}'
        header = ''.join(f'<span>{part}</span>' for part in (
            f'12/21/2026 {time}', 'FAX +1-555-0142', 'TO NORTHSIDE IMAGING', f'P.{n:02}/{case.get("pages_sent", len(case["pages"])):02}'))
        sections.append(f'<section><div class="fax">{header}</div>{content}</section>')
    return f'<meta charset="utf-8"><style>{STYLE}</style>{"".join(sections)}'


def image_only(pdf: bytes) -> bytes:
    """The same pages as 1-bit images, with no text layer, like a real fax."""
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'']
    kids = []
    with pypdfium2.PdfDocument(pdf) as document:
        for page in document:
            pixels = page.render(scale=DPI / 72, grayscale=True).to_numpy()
            height, width = pixels.shape[:2]
            image = zlib.compress(np.packbits(pixels.reshape(height, width) > 160, axis=1).tobytes(), 9)
            draw = b'612 0 0 792 0 0 cm /I Do'
            first = len(objects) + 1
            kids.append(b'%d 0 R' % first)
            objects += [
                b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R '
                b'/Resources << /XObject << /I %d 0 R >> >> >>' % (first + 1, first + 2),
                b'<< /Length %d >>\nstream\n%s\nendstream' % (len(draw), draw),
                b'<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceGray /BitsPerComponent 1 '
                b'/Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream' % (width, height, len(image), image)]
    objects[1] = b'<< /Type /Pages /Count %d /Kids [%s] >>' % (len(kids), b' '.join(kids))
    out, offsets = b'%PDF-1.4\n', []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b'%d 0 obj\n%s\nendobj\n' % (number, body)
    entries = b''.join(b'%010d 00000 n \n' % offset for offset in offsets)
    return out + (b'xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'
                  % (len(objects) + 1, entries, len(objects) + 1, len(out)))


def main() -> None:
    cases = yaml.safe_load((HERE / 'cases.yaml').read_text())
    FAXES.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        tab = browser.new_page()
        for case in cases:
            tab.set_content(html(case))
            event_id = case['event_id']
            (FAXES / f'{event_id}.pdf').write_bytes(image_only(tab.pdf(prefer_css_page_size=True)))
            (FAXES / f'{event_id}.json').write_text(json.dumps({
                'event_id': event_id, 'source': 'fax',
                'received_at': f'2026-12-21T{event_id[-4:-2]}:{event_id[-2:]}:00-05:00',
                'sender': {'fax': '+1-555-0142', 'email': None}, 'recipient': 'Northside Imaging'}, indent=2) + '\n')
        browser.close()
    DIGESTS.write_text(json.dumps({case['event_id']: digest(case) for case in cases}, indent=2) + '\n')
    print(f'{len(cases)} faxes in {FAXES}')


if __name__ == '__main__':
    main()
