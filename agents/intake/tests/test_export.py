import json

import pytest

from agents.intake.export import export
from agents.intake.tests.test_server import JOB_ID, LISTED, client, row  # noqa: F401 (fixtures)


@pytest.fixture
def dist(tmp_path):
    folder = tmp_path / 'dist'
    folder.mkdir()
    (folder / 'index.html').write_text('<html><head></head><body><div id="root"></div></body></html>')
    return folder


def test_export_matches_the_server(client, row, dist, tmp_path):  # noqa: F811
    out = tmp_path / 'site'
    assert export(out, dist) == 1
    assert json.loads((out / 'api/jobs.json').read_text()) == [LISTED]
    detail = json.loads((out / f'api/jobs/{JOB_ID}.json').read_text())
    assert detail == client.get(f'/api/jobs/{JOB_ID}').json()
    for page in detail['pages']:
        path = page['image_url'].split('?')[0]
        assert (out / path[1:]).read_bytes() == client.get(path).content
    assert 'Synthetic data' in (out / 'index.html').read_text()


def test_only_events_in_the_repo(row, dist, tmp_path):  # noqa: F811
    row['event_id'] = 'fax-from-a-clinic'
    out = tmp_path / 'site'
    assert export(out, dist) == 0
    assert [p.name for p in (out / 'api').rglob('*') if p.is_file()] == ['jobs.json']


@pytest.mark.parametrize('change', [{'status': 'failed'}, {'pdf_sha256': 'other'}])
def test_unfinished_or_changed_stops_the_export(row, dist, tmp_path, change):  # noqa: F811
    row.update(change)
    with pytest.raises(ValueError, match='fax-2026-12-21-0812'):
        export(tmp_path / 'site', dist)
