import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from agents.intake import jobs
from agents.intake.agent import Result
from agents.intake.models import Event, Page, Word, load_metadata
from agents.intake.pdf import sha256
from agents.intake.server import create_app

EVENTS = Path(__file__).parents[1] / 'events'
PDF = EVENTS / 'fax-2026-12-21-0812.pdf'
JOB_ID = '3f0c9a52-6f0e-4c39-9d64-0f1f3c7f9a11'
MARKDOWN = '# Referral: Willard Erdman, MRI — READY: submit\n\n- DOB — p1: "03/05/1982"'
EVENT = Event(**load_metadata(PDF.with_suffix('.json')).model_dump(), pages=[
    Page(page=1, text='DOB: 03/05/1982', words=[Word(text='03/05/1982', box=(0.56, 0.27, 0.66, 0.29), reading=0)]),
    Page(page=2, text='Aetna'), Page(page=3, text='PT notes')])
ROW = {'id': JOB_ID, 'event_id': 'fax-2026-12-21-0812', 'status': 'completed', 'decision': 'ready', 'error': None,
       'event': EVENT.model_dump(mode='json'), 'pdf_path': str(PDF),
       'pdf_sha256': sha256(PDF), 'started_at': '2026-12-21T09:00:00Z',
       'output_md': MARKDOWN, 'seconds': 11.5, 'cost_usd': 0.0048}
LISTED = {'id': JOB_ID, 'event_id': 'fax-2026-12-21-0812', 'source': 'fax', 'received_at': '2026-12-21T08:12:00-05:00',
          'status': 'completed', 'decision': 'ready', 'title': 'Willard Erdman, MRI', 'action': 'submit', 'error': None}


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / 'not-built'), base_url='http://localhost')


@pytest.fixture
def row(monkeypatch):
    """The one job in a stand-in database; tests change it in place."""
    row = dict(ROW)
    monkeypatch.setattr(jobs, 'connect', nullcontext)
    monkeypatch.setattr(jobs, 'list_jobs', lambda conn: [row])
    monkeypatch.setattr(jobs, 'get_job', lambda conn, job_id: row if str(job_id) == JOB_ID else None)
    return row


def test_list(client, row):
    assert client.get('/api/jobs').json() == [LISTED]


def test_detail(client, row):
    job = client.get(f'/api/jobs/{JOB_ID}').json()
    pages = job.pop('pages')
    assert job == LISTED | {
        'sender': {'fax': '+1-555-0142', 'email': None}, 'recipient': 'Northside Imaging', 'seconds': 11.5,
        'cost_usd': 0.0048, 'started_at': '2026-12-21T09:00:00Z', 'markdown': '- DOB — p1: ["03/05/1982"](#cite-0)',
        'citations': [{'page': 1, 'quote': '03/05/1982', 'found': True, 'boxes': [[0.56, 0.27, 0.66, 0.29]]}]}
    assert [p['page'] for p in pages] == [1, 2, 3]
    assert set(pages[0]) == {'page', 'text', 'image_url'}
    assert pages[0]['image_url'] == f'/api/jobs/{JOB_ID}/pages/1.png?v={sha256(PDF)[:12]}'


def test_failed_job(client, row):
    row.update(status='failed', decision=None, error='RuntimeError: rate limited', output_md=None, seconds=None)
    job = client.get(f'/api/jobs/{JOB_ID}').json()
    assert (job['title'], job['action'], job['markdown'], job['citations']) == (None, None, None, [])
    assert job['error'] == 'RuntimeError: rate limited'


def test_another_pdf_at_the_same_path_is_never_shown(client, row, tmp_path):
    row['pdf_path'] = str(tmp_path / 'fax.pdf')
    (tmp_path / 'fax.pdf').write_bytes((EVENTS / 'fax-2026-12-21-1003.pdf').read_bytes())
    assert client.get(f'/api/jobs/{JOB_ID}').json()['pages'][0]['image_url'] is None
    assert client.get(f'/api/jobs/{JOB_ID}/pages/1.png').status_code == 404


def test_pdf_gone_leaves_the_text(client, row):
    row['pdf_path'] = '/gone/fax-1.pdf'
    pages = client.get(f'/api/jobs/{JOB_ID}').json()['pages']
    assert pages[1] == {'page': 2, 'text': 'Aetna', 'image_url': None}
    response = client.get(f'/api/jobs/{JOB_ID}/pages/1.png')
    assert response.status_code == 404
    assert '/gone' not in response.json()['error']


def png_pixels(png: bytes) -> tuple[int, int, bytes]:
    """Width, height and raw rows, checking every chunk's CRC."""
    assert png[:8] == b'\x89PNG\r\n\x1a\n'
    chunks, at = {}, 8
    while at < len(png):
        size = struct.unpack('>I', png[at:at + 4])[0]
        kind, data = png[at + 4:at + 8], png[at + 8:at + 8 + size]
        assert struct.unpack('>I', png[at + 8 + size:at + 12 + size])[0] == zlib.crc32(kind + data)
        chunks[kind], at = data, at + 12 + size
    width, height, *rest = struct.unpack('>IIBBBBB', chunks[b'IHDR'])
    assert rest == [8, 0, 0, 0, 0] and b'IEND' in chunks
    return width, height, zlib.decompress(chunks[b'IDAT'])


def test_page_image(client, row):
    response = client.get(f'/api/jobs/{JOB_ID}/pages/1.png')
    assert response.headers['content-type'] == 'image/png'
    width, height, rows = png_pixels(response.content)
    assert (width, height) == (1105, 1430)  # US Letter at 130 dpi
    assert len(rows) == height * (width + 1) and min(rows) < 100 < max(rows)


def test_page_images_in_parallel(client, row):
    """pdfium crashes the process when two threads use it at once."""
    urls = [f'/api/jobs/{JOB_ID}/pages/{n}.png' for n in (1, 2, 3)] * 4
    with ThreadPoolExecutor(8) as pool:
        assert {r.status_code for r in pool.map(client.get, urls)} == {200}


def test_broken_pdf(client, row, tmp_path):
    row['pdf_path'] = str(tmp_path / 'bad.pdf')
    (tmp_path / 'bad.pdf').write_text('not a pdf')
    response = client.get(f'/api/jobs/{JOB_ID}/pages/1.png')
    assert response.status_code == 404
    assert str(tmp_path) not in response.text


@pytest.mark.parametrize('path', [
    '/api/jobs/00000000-0000-0000-0000-000000000000', '/api/jobs/not-a-uuid', '/api/nothing', '/',
    f'/api/jobs/{JOB_ID}/pages/0.png', f'/api/jobs/{JOB_ID}/pages/4.png', f'/api/jobs/{JOB_ID}/pages/x.png'])
def test_not_found(client, row, path):
    response = client.get(path)
    assert response.status_code == 404
    assert list(response.json()) == ['error']


@pytest.mark.parametrize('url', [None, 'postgresql://me:s3cret@localhost:1/db'])
def test_database_unreachable(client, monkeypatch, url):
    if url:
        monkeypatch.setenv('DATABASE_URL', url)
    for path in ('/api/jobs', f'/api/jobs/{JOB_ID}', f'/api/jobs/{JOB_ID}/pages/1.png'):
        response = client.get(path)
        assert response.status_code == 503
        assert list(response.json()) == ['error'] and 's3cret' not in response.text


def test_query_error_does_not_leak(client, row, monkeypatch):
    def broken(conn):
        raise psycopg.OperationalError('server at db.example.com closed the connection')
    monkeypatch.setattr(jobs, 'list_jobs', broken)
    response = client.get('/api/jobs')
    assert response.status_code == 503
    assert 'db.example.com' not in response.text


def test_only_local_hosts(client, row):
    assert client.get('/api/jobs', headers={'host': '127.0.0.1:8010'}).status_code == 200
    assert client.get('/api/jobs', headers={'host': 'evil.example'}).status_code == 400
    response = client.get('/api/jobs', headers={'origin': 'http://evil.example'})
    assert 'access-control-allow-origin' not in response.headers


def test_serves_the_built_page(tmp_path, row):
    (tmp_path / 'index.html').write_text('<title>Intake</title>')
    client = TestClient(create_app(tmp_path), base_url='http://localhost')
    assert 'Intake' in client.get('/').text
    assert client.get('/api/jobs').json() == [LISTED]


def test_real_database(client, database):
    job_id = jobs.start_job(database, EVENT, str(PDF), sha256(PDF))
    jobs.complete_job(database, job_id, Result(EVENT.event_id, 'READY', MARKDOWN, 11.5, 0.0048, 3))
    assert client.get('/api/jobs').json() == [LISTED | {'id': str(job_id)}]
    assert client.get(f'/api/jobs/{job_id}').json()['citations'][0]['found'] is True
    assert client.get(f'/api/jobs/{job_id}/pages/3.png').status_code == 200


def test_no_table_yet(client, database):
    database.execute('DROP SCHEMA healthcare_intake CASCADE')
    response = client.get('/api/jobs')
    assert response.status_code == 503
    assert 'agents.intake run' in response.json()['error']
