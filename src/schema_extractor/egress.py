"""A local forward proxy that lets the page browser reach public internet addresses only.

Chromium sends every connection through it: page loads, redirects (which Playwright's
request routing never sees), subresources, fetch/XHR and WebSockets. Each destination is
resolved and checked here, and the proxy connects to the exact address it checked, so a
name that later resolves elsewhere (DNS rebinding) cannot reach a private network.
Nothing is sent to a refused destination.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

HEADER_LIMIT = 64 * 1024
CONNECT_TIMEOUT_S = 30.0
ADDRESS_TIMEOUT_S = 10.0  # per address, so a dead first address leaves time for the others
RESOLVE_TIMEOUT_S = 10.0
_HOP_HEADERS = ("proxy-connection:", "connection:", "keep-alive:", "proxy-authorization:")

Resolver = Callable[[str, int], Awaitable[list[str]]]


class UnresolvableHost(ValueError):
    """The host name has no address; that is a dead link, not an unsafe one."""


_NAT64 = ipaddress.ip_network("64:ff9b::/96")
# Translation and legacy ranges that Python counts as global but that can reach, or embed,
# private IPv4 addresses on some networks.
_REFUSED_V6 = [ipaddress.ip_network(net) for net in
               ("64:ff9b:1::/48", "::/96", "fec0::/10", "2001::/32")]


def is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Whether the address is on the public internet, including any IPv4 address it embeds."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return is_public(address.ipv4_mapped)
        if address.sixtofour is not None:
            return is_public(address.sixtofour)
        if address in _NAT64:
            return is_public(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
        if any(address in net for net in _REFUSED_V6):
            return False
    return address.is_global


async def public_addresses(host: str, port: int) -> list[str]:
    """Every address of ``host``; ValueError unless all of them are public."""
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            records = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            ), RESOLVE_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError) as exc:
            raise UnresolvableHost(f"Unable to resolve URL host {host!r}") from exc
        addresses = list(dict.fromkeys(record[4][0] for record in records))
    if not addresses:
        raise UnresolvableHost(f"URL host {host!r} did not resolve to an IP address")
    for address in addresses:
        try:
            public = is_public(ipaddress.ip_address(address.split("%", 1)[0]))
        except ValueError as exc:
            raise ValueError(f"URL host {host!r} resolved to an invalid IP address") from exc
        if not public:
            raise ValueError(f"URL host {host!r} resolves to a non-public IP address")
    return addresses


async def public_address(host: str, port: int) -> str:
    """The first address of ``host``; ValueError unless every address is public."""
    return (await public_addresses(host, port))[0]


def _origin_form(target: str) -> str:
    """The path and query of an absolute ``http://`` target, exactly as the browser sent them."""
    rest = target.split("://", 1)[1]
    cut = min((i for i in (rest.find("/"), rest.find("?")) if i != -1), default=len(rest))
    tail = rest[cut:].split("#", 1)[0]
    return tail if tail.startswith("/") else "/" + tail


async def _connect(addresses: list[str], port: int) -> tuple[asyncio.StreamReader,
                                                              asyncio.StreamWriter]:
    """Connect to the first address that answers, in order (only checked addresses)."""
    error: Exception = OSError("no address to connect to")
    for address in addresses:
        try:
            return await asyncio.wait_for(asyncio.open_connection(address, port),
                                          ADDRESS_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError) as exc:
            error = exc
    raise error


def _host_port(authority: str, default_port: int) -> tuple[str, int]:
    """Split ``host:port`` or ``[v6]:port``; ValueError if malformed."""
    parts = urlsplit(f"//{authority}")
    if not parts.hostname:
        raise ValueError(f"no host in {authority!r}")
    return parts.hostname, parts.port or default_port


class EgressProxy:
    """An HTTP proxy on 127.0.0.1 for one browser; refusals are appended to ``blocked``."""

    def __init__(self, blocked: list[str], resolve: Resolver | None = None) -> None:
        self.blocked = blocked
        self._resolve = resolve or public_addresses
        self._server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self.url = ""

    async def __aenter__(self) -> EgressProxy:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0,
                                                  limit=HEADER_LIMIT)
        port = self._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        if self._server is None:
            return
        self._server.close()
        for writer in list(self._writers):  # open tunnels would keep wait_closed waiting
            writer.close()
        # Nothing may reach the network once the fetch is over (e.g. a slow DNS lookup).
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(self._server.wait_closed(), 5)

    async def _allowed(self, host: str, port: int, what: str) -> list[str] | None:
        try:
            return await self._resolve(host, port)
        except UnresolvableHost:
            return None  # a dead link fails on its own, like a direct load
        except ValueError as exc:
            self.blocked.append(f"{what}: {exc}")
            return None

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if (task := asyncio.current_task()) is not None:
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        self._writers.add(writer)
        upstream: asyncio.StreamWriter | None = None
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), CONNECT_TIMEOUT_S)
            request_line, *headers = head.decode("latin-1").split("\r\n")
            method, target, version = request_line.split(" ", 2)
            if method.upper() == "CONNECT":
                host, port = _host_port(target, 443)
                addresses = await self._allowed(host, port, f"connection to {target}")
                if addresses is None:
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return
                up_reader, upstream = await _connect(addresses, port)
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
            else:
                parts = urlsplit(target)
                if parts.scheme != "http" or not parts.hostname:
                    writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
                    return
                port = parts.port or 80
                addresses = await self._allowed(parts.hostname, port, f"request to {target}")
                if addresses is None:
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return
                up_reader, upstream = await _connect(addresses, port)
                path = _origin_form(target)
                kept = [h for h in headers if h and not h.lower().startswith(_HOP_HEADERS)]
                # One request per connection: the next one may be for another host. This costs
                # plain-http pages a new connection per request; https tunnels are unaffected.
                upstream.write("\r\n".join([f"{method} {path} {version}", *kept,
                                            "Connection: close", "", ""]).encode("latin-1"))
            await _relay(reader, writer, up_reader, upstream)
        except (OSError, ValueError, asyncio.TimeoutError, asyncio.IncompleteReadError,
                asyncio.LimitOverrunError):
            pass  # the browser sees a failed connection
        finally:
            self._writers.discard(writer)
            for stream in (upstream, writer):
                if stream is not None:
                    stream.close()


async def _relay(client_reader: asyncio.StreamReader, client_writer: asyncio.StreamWriter,
                 up_reader: asyncio.StreamReader, up_writer: asyncio.StreamWriter) -> None:
    """Copy both ways until either side closes."""

    async def copy(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
        while chunk := await source.read(65536):
            sink.write(chunk)
            await sink.drain()

    tasks = [asyncio.ensure_future(copy(client_reader, up_writer)),
             asyncio.ensure_future(copy(up_reader, client_writer))]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
