"""Fetch a user's link without letting it reach internal addresses (design doc §5.3, §4.5.1).

https on port 443 only; the name is resolved once, every address is checked, and the request goes to the checked IP
with the original name for TLS (SNI) and the Host header, so DNS can't change between the check and the connection.
Redirects are followed by hand and every hop is checked again. 5 MB while streaming, 15 s in all.
"""

import asyncio
import codecs
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address, ip_network

import httpx

MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 15.0
MAX_REDIRECTS = 5
TYPES = frozenset({"text/html", "text/plain", "application/xhtml+xml"})
USER_AGENT = "TutorBot/1.0 (fetches a page a user added to their notes; +https://main.d1bdtuu1pmh5v9.amplifyapp.com)"
REDIRECTS = frozenset({301, 302, 303, 307, 308})

# IPv6 ranges that carry an IPv4 address in their last 32 bits (IPv4-compatible, NAT64).
_V4_TAIL = (ip_network("::/96"), ip_network("64:ff9b::/96"))
# A last label that is all digits or hex means a numeric host in a notation `ip_address` rejects (127.1, 0x7f.1,
# 2130706433, 1.2.3.04); `getaddrinfo` would still turn it into an address. No real TLD looks like this.
_NUMERIC = re.compile(r"\d+|0x[0-9a-f]*", re.I)

MESSAGES = {
    "bad_url": "This doesn't look like a valid link.",
    "not_https": "Only https:// links can be added.",
    "bad_port": "Only links on the standard https port (443) can be added.",
    "userinfo": "Links with a user name or password can't be added.",
    "blocked_address": "This link isn't allowed (private address).",
    "unresolvable": "Couldn't find that website.",
    "unreachable": "Couldn't connect to the site.",
    "too_many_redirects": "The link redirects too many times.",
    "http_error": "The site returned an error.",
    "bad_type": "This link isn't a web page or plain text.",
    "too_big": "The page is over 5 MB.",
    "timeout": "The site took too long to respond.",
}

Resolver = Callable[[str], Awaitable[list[str]]]


class FetchError(Exception):
    """A link that can't be fetched: `reason` is a code from MESSAGES, `message` is what the user sees."""

    def __init__(self, reason: str, message: str | None = None, status: int | None = None):
        self.reason = reason
        self.message = message or MESSAGES[reason]
        self.status = status  # the HTTP status of an http_error
        super().__init__(self.message)


@dataclass(frozen=True)
class Fetched:
    url: str  # after redirects, with the host name (not the pinned IP)
    status: int
    content_type: str  # media type only, lower case
    content: bytes
    encoding: str | None = None  # the charset the server declared

    @property
    def text(self) -> str:
        enc = self.encoding or "utf-8"
        try:
            codecs.lookup(enc)
        except LookupError:
            enc = "utf-8"
        return self.content.decode(enc, errors="replace")


async def fetch_page(
    url: str, *, resolve: Resolver | None = None, transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = TIMEOUT,
) -> Fetched:
    """GET a public https page, or raise FetchError. `resolve` and `transport` are for tests."""
    try:
        async with asyncio.timeout(timeout):
            return await _fetch(_parse(url), resolve or _resolve, transport, timeout)
    except (TimeoutError, httpx.TimeoutException):
        raise FetchError("timeout") from None
    except httpx.InvalidURL:
        raise FetchError("bad_url") from None
    except httpx.HTTPError:
        raise FetchError("unreachable") from None


async def _fetch(url: httpx.URL, resolve: Resolver, transport, timeout: float) -> Fetched:
    async with httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},  # no gzip that inflates past 5 MB
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _check_url(url)
            request = _pinned(client, url, await vet(url.host, resolve))
            response = await client.send(request, stream=True)
            try:
                if response.status_code in REDIRECTS:
                    url = url.join(_location(response))
                    continue
                if not 200 <= response.status_code < 300:
                    raise FetchError("http_error", f"The site returned an error ({response.status_code}).",
                                     response.status_code)
                return await _read(url, response)
            finally:
                await response.aclose()
    raise FetchError("too_many_redirects")


def _parse(url: str) -> httpx.URL:
    try:
        return httpx.URL(url.strip())
    except (httpx.InvalidURL, TypeError):
        raise FetchError("bad_url") from None


def _check_url(url: httpx.URL) -> None:
    if url.scheme != "https":
        raise FetchError("not_https")
    if not url.host:
        raise FetchError("bad_url")
    if url.userinfo:
        raise FetchError("userinfo")
    if url.port not in (None, 443):
        raise FetchError("bad_port")


async def vet(host: str, resolve: Resolver | None = None) -> str:
    """The address to connect to: the literal, or the first DNS answer, once every answer is public. The browser's
    guarding proxy (guard_proxy.py) runs the same check on every connection a page makes."""
    resolve = resolve or _resolve
    try:
        ips = [ip_address(host)]
    except ValueError:
        if _NUMERIC.fullmatch(host.rsplit(".", 1)[-1]):
            raise FetchError("blocked_address") from None
        try:
            ips = [ip_address(a) for a in await resolve(host)]
        except ValueError:
            raise FetchError("unresolvable") from None
    if not ips:
        raise FetchError("unresolvable")
    if any(_blocked(ip) for ip in ips):
        raise FetchError("blocked_address")
    # ponytail: only the first address is tried; fall back to the others if sites with a dead first address show up.
    return str(ips[0])


def _blocked(ip: IPv4Address | IPv6Address) -> bool:
    """Anything not on the public internet, including IPv4 inside IPv6 (mapped, compatible, 6to4, Teredo, NAT64)."""
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        return True
    return isinstance(ip, IPv6Address) and any(_blocked(v4) for v4 in _embedded_v4(ip))


def _embedded_v4(ip: IPv6Address) -> list[IPv4Address]:
    found = [ip.ipv4_mapped, ip.sixtofour, *(ip.teredo or ())]
    if any(ip in net for net in _V4_TAIL):
        found.append(IPv4Address(int(ip) & 0xFFFFFFFF))
    return [a for a in found if a is not None]


def _pinned(client: httpx.AsyncClient, url: httpx.URL, ip: str) -> httpx.Request:
    """A GET to `ip` that still says `url`'s host name in the Host header and the TLS handshake."""
    return client.build_request(
        "GET", url.copy_with(host=ip),
        headers={"Host": url.netloc.decode("ascii")},
        extensions={"sni_hostname": url.raw_host.decode("ascii")},
    )


def _location(response: httpx.Response) -> str:
    location = response.headers.get("location")
    if not location:
        raise FetchError("http_error", f"The site returned an error ({response.status_code}).")
    return location


async def _read(url: httpx.URL, response: httpx.Response) -> Fetched:
    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in TYPES:
        raise FetchError("bad_type")
    length = response.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_BYTES:
        raise FetchError("too_big")
    body = bytearray()  # identity encoding was asked for, so a chunk is at most what the server sent
    async for chunk in response.aiter_bytes():
        body += chunk
        if len(body) > MAX_BYTES:
            raise FetchError("too_big")
    return Fetched(str(url), response.status_code, content_type, bytes(body), response.charset_encoding)


async def _resolve(host: str) -> list[str]:
    """Every address `host` resolves to (IPv4 and IPv6), or [] if it doesn't."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return []
    return list(dict.fromkeys(info[4][0] for info in infos))
