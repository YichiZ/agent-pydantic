"""Ingest service, step 1 of the pipeline: the phone webhook writes each event (raw file, then row) and enqueues it.
Also serves the events as JSON for the status page in web/.

POST /webhooks/phone     signed phone event -> raw/phone/{id}.json + events row + resolve_tenant.delay(event_id)
GET  /api/events       newest events and a count per status
GET  /api/events/{id}  one event with its raw content and its jobs

`python -m agents.wip.archive.intake_v0.ingest` serves on HOST:PORT (default 127.0.0.1:8000).
"""

import hashlib
import hmac
import json
import logging
import os
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from agents.wip.archive.intake_v0 import db
from agents.wip.archive.intake_v0.tasks import store_and_enqueue

log = logging.getLogger(__name__)
MAX_BODY = 1_000_000  # bytes; a call transcript is far smaller
EVENT_PATH = re.compile(r'/api/events/(\d+)')


def signature_ok(body: bytes, header: str | None, secret: str) -> bool:
    """HMAC-SHA256 of the body, hex, in X-Webhook-Signature. Match this to the phone provider's real scheme when
    wiring the service."""
    if not secret or not header:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


class Handler(BaseHTTPRequestHandler):
    def send_json(self, status: int, payload: Any) -> None:
        data = json.dumps(payload, default=str).encode()  # default=str: timestamps
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:  # noqa: N802
        if self.path != '/webhooks/phone':
            return self.send_json(HTTPStatus.NOT_FOUND, {'error': 'not found'})
        length = int(self.headers.get('Content-Length') or 0)
        if not 0 < length <= MAX_BODY:
            return self.send_json(HTTPStatus.BAD_REQUEST, {'error': 'body empty or too large'})
        body = self.rfile.read(length)
        if not signature_ok(body, self.headers.get('X-Webhook-Signature'), os.environ.get('PHONE_WEBHOOK_SECRET', '')):
            return self.send_json(HTTPStatus.UNAUTHORIZED, {'error': 'bad signature'})
        try:
            source_id = json.loads(body)['id']
            db.raw_key('phone', source_id)
        except (ValueError, KeyError, TypeError):
            return self.send_json(HTTPStatus.BAD_REQUEST, {'error': 'body must be JSON with a safe string "id"'})
        try:
            with db.connect() as conn:
                event_id = store_and_enqueue(conn, 'phone', source_id, body)
        except Exception:  # not stored: a non-2xx makes the phone provider send it again
            log.exception('storing phone event %s failed', source_id)
            return self.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {'error': 'not stored; retry'})
        self.send_json(HTTPStatus.OK, {'event_id': event_id, 'duplicate': event_id is None})

    def do_GET(self) -> None:  # noqa: N802
        if self.path == '/api/events':
            with db.connect() as conn:
                return self.send_json(HTTPStatus.OK, {'counts': db.status_counts(conn),
                                                      'events': db.list_events(conn)})
        if match := EVENT_PATH.fullmatch(self.path):
            with db.connect() as conn:
                event = db.get_event(conn, int(match.group(1)))
                jobs = db.jobs_for(conn, event['id']) if event else []
            if event is None:
                return self.send_json(HTTPStatus.NOT_FOUND, {'error': 'no such event'})
            return self.send_json(HTTPStatus.OK, event | {'raw': db.read_raw(event['raw_path']), 'jobs': jobs})
        self.send_json(HTTPStatus.NOT_FOUND, {'error': 'not found'})


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    host, port = os.environ.get('HOST', '127.0.0.1'), int(os.environ.get('PORT', '8000'))
    log.info('ingest on http://%s:%s', host, port)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == '__main__':
    main()
