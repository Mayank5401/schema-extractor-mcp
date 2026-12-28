"""The egress proxy's address rules and connection handling (offline)."""
import asyncio
import ipaddress

import pytest

from schema_extractor import egress
from schema_extractor.egress import EgressProxy, _connect, _origin_form, is_public


@pytest.mark.parametrize("address, public", [
    ("8.8.8.8", True), ("2606:4700::1111", True),
    ("127.0.0.1", False), ("10.0.0.1", False), ("169.254.169.254", False), ("::1", False),
    ("::ffff:10.0.0.1", False),          # IPv4-mapped
    ("64:ff9b::a9fe:a9fe", False),       # NAT64 of 169.254.169.254
    ("64:ff9b::808:808", True),          # NAT64 of 8.8.8.8
    ("2002:7f00:1::", False),            # 6to4 of 127.0.0.1
    ("::7f00:1", False), ("fec0::1", False), ("2001:0:1::1", False), ("64:ff9b:1::1", False),
])
def test_only_public_addresses_pass(address, public):
    assert is_public(ipaddress.ip_address(address)) is public


@pytest.mark.parametrize("target, path", [
    ("http://h//files/r.html", "//files/r.html"), ("http://h/a?", "/a?"),
    ("http://h:80?x=1", "/?x=1"), ("http://h", "/"), ("http://h/p#frag", "/p"),
    ("http://[2606:4700::1]:8080/x?y", "/x?y"),
])
def test_requests_are_forwarded_with_their_path_unchanged(target, path):
    assert _origin_form(target) == path


async def _connect_to(proxy, request: bytes) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", int(proxy.url.rsplit(":", 1)[1]))
    writer.write(request)
    await writer.drain()
    try:
        return await asyncio.wait_for(reader.read(200), 5)
    finally:
        writer.close()


@pytest.mark.asyncio
async def test_unsafe_hosts_are_refused_and_dead_hosts_are_not_reported():
    async def resolve(host, port):
        if host == "dead.invalid":
            raise egress.UnresolvableHost("Unable to resolve URL host 'dead.invalid'")
        raise ValueError(f"URL host {host!r} resolves to a non-public IP address")

    blocked: list[str] = []
    async with EgressProxy(blocked, resolve) as proxy:
        answer = await _connect_to(proxy, b"CONNECT internal.example:443 HTTP/1.1\r\n\r\n")
        assert answer.startswith(b"HTTP/1.1 403")
        await _connect_to(proxy, b"GET http://dead.invalid/x HTTP/1.1\r\nHost: dead.invalid\r\n\r\n")
    assert len(blocked) == 1 and "internal.example" in blocked[0]


@pytest.mark.asyncio
async def test_nothing_is_left_running_after_the_proxy_closes():
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def slow_resolve(host, port):
        started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return ["93.184.216.34"]

    async with EgressProxy([], slow_resolve) as proxy:
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", int(proxy.url.rsplit(":", 1)[1]))
        writer.write(b"CONNECT slow.example:443 HTTP/1.1\r\n\r\n")
        await writer.drain()
        await asyncio.wait_for(started.wait(), 5)
    assert cancelled.is_set()
    writer.close()


@pytest.mark.asyncio
async def test_a_dead_first_address_falls_back_to_the_next():
    async def answer(reader, writer):
        writer.write(b"hi")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        reader, writer = await _connect(["::1", "127.0.0.1"], port)  # nothing on ::1
        assert await reader.read(2) == b"hi"
        writer.close()
    finally:
        server.close()
        await server.wait_closed()
