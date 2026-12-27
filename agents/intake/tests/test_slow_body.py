"""A request whose body doesn't arrive is dropped; one whose answer takes long is not. Over real connections: the test
client always sends the whole body."""

import asyncio
import socket
import threading
import time

import pytest
import uvicorn

from agents.intake.hosted import app as api
from agents.intake.hosted import errors
from agents.intake.hosted.settings import load
from agents.intake.tests.test_app import ENV, work_header

BODY = b'{"job_id": "00000000-0000-0000-0000-000000000000"}'


@pytest.fixture
def port(monkeypatch):
    """A server that allows a body half a second, and works on a job for a second and a half."""
    async def work(_self, _job_id):
        await asyncio.sleep(1.5)

    monkeypatch.setattr(errors, 'BODY_S', 0.5)
    monkeypatch.setattr(api, 'can_work', lambda _job_id: True)
    monkeypatch.setattr(api.Service, 'work', work)
    with socket.create_server(('127.0.0.1', 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(api.create_app(load(ENV), None), log_level='critical'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]})
        thread.start()
        yield listener.getsockname()[1]
        server.should_exit = True
        thread.join()


SIGNED = {'Authorization': 'Bearer a.b.c', **work_header()}


def post(port: int, path: str, *pieces: bytes, headers: dict = SIGNED) -> tuple[bytes, float]:
    """Everything the server sends until it closes the connection, and after how long. `pieces` are sent 0.2 s apart."""
    head = [f'POST {path} HTTP/1.1', 'Host: x', 'Content-Type: application/json', f'Content-Length: {len(BODY)}',
            *(f'{name}: {value}' for name, value in headers.items())]
    with socket.create_connection(('127.0.0.1', port), timeout=10) as conn:
        start = time.monotonic()
        conn.sendall('\r\n'.join([*head, '', '']).encode())
        for piece in pieces:
            conn.sendall(piece)
            time.sleep(0.2)
        answer = b''
        while received := conn.recv(10_000):
            answer += received
            if b'"ended"' in answer:
                break
        return answer, time.monotonic() - start


@pytest.mark.parametrize('path', ['/api/runs', '/api/chat', '/internal/work'])
@pytest.mark.parametrize('pieces', [[], [b'{'], [b' '] * 3], ids=['nothing', 'one byte', 'a byte at a time'])
def test_an_unfinished_body_is_dropped(port, path, pieces):
    answer, seconds = post(port, path, *pieces)
    assert answer.startswith(b'HTTP/1.1 408') and b'did not arrive' in answer
    assert seconds < 1.5


@pytest.mark.parametrize(('path', 'status'), [('/api/chat', b'401'), ('/api/nothing', b'401'), ('/internal/work', b'403')])
def test_a_stranger_is_refused_before_the_body(port, path, status):
    answer, seconds = post(port, path, headers={})
    assert answer.startswith(b'HTTP/1.1 ' + status)
    assert seconds < 0.4


def test_a_long_answer_is_not_cut(port):
    answer, seconds = post(port, '/internal/work', BODY[:9], BODY[9:])
    assert answer.startswith(b'HTTP/1.1 200') and seconds > 1.5
