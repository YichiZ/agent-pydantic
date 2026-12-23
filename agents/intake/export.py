"""The viewer as plain files, for a static host: the built page, every synthetic referral's data and its page images.
A public copy, so it takes only events committed to this repo, which are made up. Never export a clinic's referrals."""

import json
import shutil
from pathlib import Path

from fastapi.encoders import jsonable_encoder

from agents.intake import jobs
from agents.intake.pdf import page_png
from agents.intake.server import DIST, detailed, listed, pdf_of

EVENTS = Path(__file__).parent / 'events'
# The host serves `/api/jobs` from `/api/jobs.json`: a file and a folder can't share a name.
REWRITES = [{'source': '/api/jobs', 'target': '/api/jobs.json', 'status': '200'},
            {'source': '/api/jobs/<id>', 'target': '/api/jobs/<id>.json', 'status': '200'}]
HEAD = """<meta name="robots" content="noindex" />
<style>.notice{height:2rem;line-height:2rem;text-align:center}.app{height:calc(100dvh - 2rem)}</style></head>"""
NOTICE = '<body><p class="notice">Synthetic data. No real patients.</p>'


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(jsonable_encoder(value)))


def export(out: Path, dist: Path = DIST, events: Path = EVENTS) -> int:
    """Write the site to `out`, a new folder. Returns the number of referrals."""
    shutil.copytree(dist, out)  # fails if `out` exists, so nothing is overwritten
    page = out / 'index.html'
    page.write_text(page.read_text().replace('</head>', HEAD, 1).replace('<body>', NOTICE, 1))
    api = out / 'api' / 'jobs'
    api.mkdir(parents=True)
    with jobs.connect() as conn:
        rows = [jobs.get_job(conn, row['id']) for row in jobs.list_jobs(conn)
                if (events / f'{row["event_id"]}.pdf').is_file()]
    for row in rows:
        pdf = pdf_of(row)
        if row['status'] != 'completed' or pdf is None:
            raise ValueError(f'{row["event_id"]} is {row["status"]}, or its PDF changed: run it again first')
        job = detailed(row)
        folder = api / str(row['id']) / 'pages'
        folder.mkdir(parents=True)
        for p in job['pages']:
            (folder / f'{p["page"]}.png').write_bytes(page_png(pdf, p['page']))
        write_json(api / f'{row["id"]}.json', job)
    write_json(out / 'api' / 'jobs.json', [listed(row) for row in rows])
    return len(rows)
