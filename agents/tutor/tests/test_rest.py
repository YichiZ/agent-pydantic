import json
import uuid

import httpx
import pytest

from agents.tutor.store import INDEX_RPCS, INDEX_TIMEOUT_S, TIMEOUT_S, DataError, rest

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


def test_indexing_calls_wait_longer_than_a_chat_turns():
    waits = {}

    def handler(request: httpx.Request) -> httpx.Response:
        waits[request.url.path.rsplit("/", 1)[-1]] = request.extensions["timeout"]["read"]
        return httpx.Response(200, json=None)

    st, id_ = store(handler), uuid.UUID(int=1)
    st.claim_source(id_, id_, None)
    st.record_snapshot(id_, "lease", 1, "t")
    st.reserve_source_bytes(id_, "lease", 1)
    st.stage_source_chunks(id_, "lease", [])
    st.commit_source_index(id_, "lease", {})
    st.fail_source(id_, "lease", "failed")
    assert waits == dict.fromkeys(INDEX_RPCS, INDEX_TIMEOUT_S) and INDEX_TIMEOUT_S == 60
    st.claim_chat(id_, id_)
    assert waits["claim_chat"] == TIMEOUT_S == 10


def test_postgres_gives_up_on_an_indexing_call_before_the_client(conn):
    """PostgREST applies a function's own statement_timeout in place of its login role's (8 s on Supabase). It should
    end first, so a call the client gave up on is normally rolled back, not still writing."""
    rows = conn.execute("SELECT proname, proconfig FROM pg_proc WHERE pronamespace = 'tutor'::regnamespace").fetchall()
    limits = {name: c.removeprefix("statement_timeout=") for name, config in rows for c in config or []
              if c.startswith("statement_timeout=")}
    assert limits == dict.fromkeys(INDEX_RPCS, "50s") and 50 < INDEX_TIMEOUT_S
