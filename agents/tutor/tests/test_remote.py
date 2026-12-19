import json
import uuid

import httpx
import pytest

from agents.tutor import db
from agents.tutor.remote import DataError, Remote

URL = "https://ref.supabase.co/functions/v1/tutor-data"


def remote(handler) -> Remote:
    return Remote(URL, "s3cret", transport=httpx.MockTransport(handler))


def test_sends_op_args_and_secret_and_returns_result():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers["x-tutor-secret"], json.loads(request.content)))
        return httpx.Response(200, json={"result": [["Book", "00000000-0000-0000-0000-000000000001"]]})

    pid = uuid.UUID(int=7)
    assert remote(handler).sources(pid) == {"Book": uuid.UUID(int=1)}
    assert seen == [(URL, "s3cret", {"op": "sources", "args": {"project_id": str(pid)}})]


@pytest.mark.parametrize("response", [httpx.Response(401, json={"error": "bad or missing x-tutor-secret"}),
                                      httpx.Response(500, json={"error": "data op failed"}),
                                      httpx.Response(502, text="<html>gateway</html>"),
                                      httpx.Response(200, text="not json")])
def test_any_failure_is_a_data_error(response):
    with pytest.raises(DataError):
        remote(lambda _r: response).count_turn()


def test_network_errors_and_timeouts_are_data_errors():
    def handler(request):
        raise httpx.ConnectTimeout("timed out", request=request)

    with pytest.raises(DataError):
        remote(handler).count_turn()


def test_every_call_has_a_timeout():
    r = Remote(URL, "s3cret")
    assert r._http.timeout.read == r._http.timeout.connect == 10


def test_has_every_store_op():
    assert all(callable(getattr(Remote, op, None)) for op in db.STORE_OPS)
