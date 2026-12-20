import json
import uuid

import httpx
import pytest

from agents.tutor.store import TIMEOUT_S, DataError, rest

URL = "https://ref.supabase.co"


def store(handler):
    return rest(URL, "anon-key", "agent-jwt", transport=httpx.MockTransport(handler))


def test_calls_the_rpc_with_supabase_headers_and_named_args():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"source_id": str(uuid.UUID(int=1)), "section_key": "k"}])

    pid = uuid.UUID(int=7)
    assert store(handler).section_ref(pid, "Book", "A › B") == (uuid.UUID(int=1), "k")
    (r,) = seen
    assert str(r.url) == f"{URL}/rest/v1/rpc/section_ref" and r.method == "POST"
    assert (r.headers["apikey"], r.headers["authorization"]) == ("anon-key", "Bearer agent-jwt")
    assert (r.headers["content-profile"], r.headers["accept-profile"]) == ("tutor", "tutor")
    assert json.loads(r.content) == {"project": str(pid), "source_name": "Book", "path": "A › B"}


def test_void_function_with_empty_body_is_fine():
    store(lambda _r: httpx.Response(204)).record_attempt(uuid.UUID(int=1), None, uuid.UUID(int=2), "k", "p", "q",
                                                         "a", 1, "f")


@pytest.mark.parametrize("response", [httpx.Response(401, json={"message": "JWT expired"}),
                                      httpx.Response(404, json={"code": "PGRST202"}),
                                      httpx.Response(502, text="<html>gateway</html>"),
                                      httpx.Response(200, text="not json")])
def test_any_failure_is_a_one_line_data_error(response):
    with pytest.raises(DataError) as e:
        store(lambda _r: response).begin_turn(uuid.UUID(int=1), None, {})
    assert "\n" not in str(e.value) and "JWT" not in str(e.value)


def test_network_errors_and_timeouts_are_data_errors():
    def handler(request):
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(DataError):
        store(handler).begin_turn(uuid.UUID(int=1), None, {})


def test_every_call_has_a_timeout():
    assert TIMEOUT_S == 10
