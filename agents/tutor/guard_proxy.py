"""The local proxy every request of the headless browser goes through (design doc §5.3, "SSRF with a browser").

Chromium is launched with `--proxy-server` pointed here, so the page's navigations, redirects, sub-resources and
scripts all arrive as `CONNECT host:port`. Each one gets fetch.py's check: port 443 only, the name resolved once,
every address public, and the tunnel opened to that checked address, so DNS can't change in between. Anything else
(plain-http requests, other ports, private addresses) is refused with 403. TLS stays end to end between Chromium and
the site; the proxy only sees host names.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from agents.tutor import fetch

HEAD_MAX = 8192
Opener = Callable[[str, int], Awaitable[tuple[asyncio.StreamReader, asyncio.StreamWriter]]]
log = logging.getLogger(__name__)


class GuardProxy:
    """`async with GuardProxy() as proxy:` serves on 127.0.0.1 (`proxy.url`); `blocked` lists refused targets.
    `resolve` and `open_connection` are for tests."""

    def __init__(self, resolve: fetch.Resolver | None = None, open_connection: Opener | None = None):
        self.resolve = resolve
        self.open = open_connection or asyncio.open_connection
        self.blocked: list[str] = []
        self.allowed: list[str] = []
        self._server: asyncio.Server | None = None

    async def __aenter__(self) -> "GuardProxy":
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self

    async def __aexit__(self, *exc) -> None:
        assert self._server
        self._server.close()
        self._server.close_clients()
        await self._server.wait_closed()

    @property
    def url(self) -> str:
        assert self._server
        return f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), fetch.TIMEOUT)
            if len(head) > HEAD_MAX:
                raise ValueError("header too long")
            method, target, _ = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ", 2)
            upstream = await self._connect(method, target)
        except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            await _refuse(writer)
            return
        if upstream is None:
            await _refuse(writer)
            return
        up_reader, up_writer = upstream
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    async def _connect(self, method: str, target: str):
        """The checked upstream connection for `CONNECT host:443`, else None (logged in `blocked`)."""
        host, _, port = target.rpartition(":")
        host = host.strip("[]")
        if method != "CONNECT" or port != "443" or not host:
            self.blocked.append(f"{method} {target}")
            return None
        try:
            ip = await fetch.vet(host, self.resolve)
        except fetch.FetchError:
            self.blocked.append(target)
            return None
        self.allowed.append(target)
        return await asyncio.wait_for(self.open(ip, 443), fetch.TIMEOUT)


async def _refuse(writer: asyncio.StreamWriter) -> None:
    try:
        writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
        await writer.drain()
    except OSError:
        pass
    writer.close()


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()
