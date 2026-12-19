import asyncio

import httpx
import pytest

from agents.tutor import fetch
from agents.tutor.fetch import FetchError, fetch_page

PUBLIC = "93.184.216.34"
PUBLIC6 = "2606:2800:220:1:248:1893:25c8:1946"
HTML = {"content-type": "text/html; charset=utf-8"}


def resolver(*answers: list[str]):
    """A fake DNS: each call returns the next answer (the last one repeats); `calls` records the names."""
    calls: list[str] = []

    async def resolve(host: str) -> list[str]:
        calls.append(host)
        return answers[min(len(calls), len(answers)) - 1]

    resolve.calls = calls
    return resolve


def page(body: bytes = b"<p>hi</p>", headers=HTML, status: int = 200):
    return lambda request: httpx.Response(status, headers=headers, content=body)


def run(url: str, handler=page(), resolve=None, **kw) -> fetch.Fetched:
    resolve = resolve or resolver([PUBLIC])
    return asyncio.run(fetch_page(url, resolve=resolve, transport=httpx.MockTransport(handler), **kw))


def reason(url: str, handler=page(), resolve=None, **kw) -> str:
    with pytest.raises(FetchError) as e:
        run(url, handler, resolve, **kw)
    assert e.value.message == str(e.value) and e.value.message.endswith(".")
    return e.value.reason


def test_happy_path_pins_the_vetted_ip_and_keeps_the_host_name():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, headers=HTML, content="<p>café</p>".encode())

    got = run("https://Example.com/a?b=1", handler)
    assert (got.url, got.status, got.content_type, got.text) == (
        "https://example.com/a?b=1", 200, "text/html", "<p>café</p>")
    (req,) = seen
    assert req.url.host == PUBLIC and req.url.port is None
    assert req.headers["host"] == "example.com"
    assert req.extensions["sni_hostname"] == "example.com"
    assert req.headers["user-agent"] == fetch.USER_AGENT
    assert req.headers["accept-encoding"] == "identity"  # a compressed page can't inflate past 5 MB in memory


def test_ipv6_answer_is_pinned_in_brackets():
    seen = []
    run("https://example.com/", lambda r: seen.append(r) or page()(r), resolver([PUBLIC6]))
    assert seen[0].url.host == PUBLIC6 and str(seen[0].url).startswith(f"https://[{PUBLIC6}]/")


@pytest.mark.parametrize("ctype", ["text/plain", "application/xhtml+xml; charset=utf-8", "TEXT/HTML"])
def test_accepted_content_types(ctype):
    assert run("https://example.com/", page(headers={"content-type": ctype})).status == 200


@pytest.mark.parametrize("url,code", [
    ("http://example.com/", "not_https"),
    ("ftp://example.com/", "not_https"),
    ("example.com", "not_https"),
    ("https://example.com:8443/", "bad_port"),
    ("https://example.com:80/", "bad_port"),
    ("https://user:pw@example.com/", "userinfo"),
    ("https://user@example.com/", "userinfo"),
    ("https:///nohost", "bad_url"),
    ("not a url at all \x00", "bad_url"),
])
def test_rejects_bad_urls(url, code):
    assert reason(url) == code


def test_explicit_port_443_is_fine():
    assert run("https://example.com:443/").status == 200


@pytest.mark.parametrize("ip", [
    "10.0.0.1", "172.16.0.1", "192.168.1.1",  # private
    "127.0.0.1", "127.8.9.10", "::1",  # loopback
    "169.254.169.254", "169.254.1.1", "fe80::1",  # link-local, cloud metadata
    "224.0.0.1", "ff02::1",  # multicast
    "240.0.0.1", "255.255.255.255",  # reserved, broadcast
    "0.0.0.0", "::",  # unspecified
    "100.64.0.1", "100.127.255.254",  # carrier-grade NAT
    "198.18.0.1", "192.0.2.1", "2001:db8::1",  # benchmarking, documentation
    "fc00::1", "fd12:3456::1",  # unique local
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.169.254",  # IPv4-mapped
    "::127.0.0.1", "::a9fe:a9fe",  # IPv4-compatible
    "2002:7f00:1::1", "2002:a9fe:a9fe::",  # 6to4 wrapping loopback and metadata
    "2001:0:4136:e378:8000:63bf:80ff:fffe",  # Teredo (client 127.0.0.1)
    "64:ff9b::a9fe:a9fe", "64:ff9b::7f00:1",  # NAT64 wrapping metadata and loopback
])
def test_rejects_internal_addresses_from_dns(ip):
    assert reason("https://example.com/", resolve=resolver([ip])) == "blocked_address"


def test_rejects_when_any_resolved_address_is_internal():
    assert reason("https://example.com/", resolve=resolver([PUBLIC, "10.0.0.1"])) == "blocked_address"


@pytest.mark.parametrize("host", [
    "127.0.0.1", "[::1]", "[::ffff:7f00:1]", "169.254.169.254", "[fd00::1]",
])
def test_rejects_ip_literals_without_dns(host):
    resolve = resolver([PUBLIC])
    assert reason(f"https://{host}/", resolve=resolve) == "blocked_address"
    assert resolve.calls == []


@pytest.mark.parametrize("host", ["2130706433", "0x7f.1", "017700000001", "127.1", "0x7f000001", "1.2.3.04"])
def test_rejects_odd_numeric_ip_notations(host):
    resolve = resolver([PUBLIC])
    assert reason(f"https://{host}/", resolve=resolve) in {"blocked_address", "bad_url"}  # httpx refuses some itself
    assert resolve.calls == []


def test_public_ip_literal_is_fetched_without_dns():
    resolve = resolver(["10.0.0.1"])
    assert run(f"https://{PUBLIC}/", resolve=resolve).status == 200 and resolve.calls == []


def test_unresolvable_name():
    assert reason("https://nope.invalid/", resolve=resolver([])) == "unresolvable"


def test_rebinding_cannot_swap_the_address_after_the_check():
    """DNS answers public, then private: the one request goes to the public IP, and no second lookup is made."""
    resolve = resolver([PUBLIC], ["127.0.0.1"])
    seen = []
    run("https://example.com/", lambda r: seen.append(r.url.host) or page()(r), resolve)
    assert seen == [PUBLIC] and resolve.calls == ["example.com"]


def redirects(*locations: str, final=page()):
    """Answers each request with the next redirect, then the final page; records the requests."""
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        if len(seen) <= len(locations):
            return httpx.Response(302, headers={"location": locations[len(seen) - 1]})
        return final(request)

    handler.seen = seen
    return handler


def test_follows_redirects_and_reports_the_final_url():
    handler = redirects("/b", "https://other.example/c")
    got = run("https://example.com/a", handler)
    assert got.url == "https://other.example/c"
    assert [r.headers["host"] for r in handler.seen] == ["example.com", "example.com", "other.example"]


@pytest.mark.parametrize("location", [
    "https://169.254.169.254/latest/meta-data/",
    "https://[::ffff:a9fe:a9fe]/",
    "https://2130706433/",
])
def test_redirect_to_internal_literal_is_blocked(location):
    handler = redirects(location)
    assert reason("https://example.com/", handler) == "blocked_address"
    assert len(handler.seen) == 1


def test_redirect_to_a_name_that_resolves_internal_is_blocked():
    """Every hop is re-resolved and re-checked: the same host now answers with a private address."""
    handler = redirects("https://example.com/next")
    resolve = resolver([PUBLIC], ["10.1.2.3"])
    assert reason("https://example.com/", handler, resolve) == "blocked_address"
    assert len(handler.seen) == 1


@pytest.mark.parametrize("location,code", [
    ("http://example.com/", "not_https"),
    ("https://example.com:8080/", "bad_port"),
    ("https://u:p@example.com/", "userinfo"),
])
def test_redirect_hops_are_revalidated(location, code):
    assert reason("https://example.com/", redirects(location)) == code


def test_redirect_limit():
    assert run("https://example.com/", redirects(*["/r"] * 5)).status == 200
    assert reason("https://example.com/", redirects(*["/r"] * 6)) == "too_many_redirects"


def test_redirect_without_location_is_an_http_error():
    assert reason("https://example.com/", page(status=302, headers={})) == "http_error"


@pytest.mark.parametrize("status", [404, 500])
def test_error_status(status):
    assert reason("https://example.com/", page(status=status)) == "http_error"
    with pytest.raises(FetchError) as e:
        run("https://example.com/", page(status=status))
    assert e.value.status == status


def test_vet_is_the_check_the_browser_proxy_shares():
    assert asyncio.run(fetch.vet("example.com", resolver([PUBLIC]))) == PUBLIC
    with pytest.raises(FetchError, match="private address"):
        asyncio.run(fetch.vet("example.com", resolver([PUBLIC, "10.0.0.1"])))


@pytest.mark.parametrize("ctype", ["application/pdf", "image/png", "application/json", "text/htmlx", ""])
def test_bad_content_type(ctype):
    headers = {"content-type": ctype} if ctype else {}
    assert reason("https://example.com/", page(headers=headers)) == "bad_type"


def test_oversize_stream_without_content_length_stops_reading():
    pulled = []

    async def endless():
        while True:
            pulled.append(1)
            yield b"x" * 65536

    def handler(request):
        return httpx.Response(200, headers=HTML, content=endless())

    assert reason("https://example.com/", handler) == "too_big"
    assert len(pulled) * 65536 <= fetch.MAX_BYTES + 65536


def test_oversize_by_content_length_is_rejected_before_reading():
    headers = {**HTML, "content-length": str(fetch.MAX_BYTES + 1)}
    assert reason("https://example.com/", page(headers=headers)) == "too_big"


def test_exactly_the_limit_is_fine():
    assert len(run("https://example.com/", page(b"x" * fetch.MAX_BYTES)).content) == fetch.MAX_BYTES


def test_total_timeout():
    async def slow(request):
        await asyncio.sleep(5)
        return page()(request)

    assert reason("https://example.com/", slow, timeout=0.05) == "timeout"


def test_slow_dns_counts_toward_the_timeout():
    async def slow_resolve(host):
        await asyncio.sleep(5)
        return [PUBLIC]

    assert reason("https://example.com/", resolve=slow_resolve, timeout=0.05) == "timeout"


def test_connection_failure():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    assert reason("https://example.com/", handler) == "unreachable"


def test_messages_are_user_facing():
    assert FetchError("blocked_address").message == "This link isn't allowed (private address)."
    assert FetchError("too_big").message == "The page is over 5 MB."
    assert FetchError("timeout").message == "The site took too long to respond."


def test_default_resolver_returns_addresses_for_a_numeric_host():
    """The real resolver, on a name that needs no network."""
    assert asyncio.run(fetch._resolve("127.0.0.1")) == ["127.0.0.1"]
