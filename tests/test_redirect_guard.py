"""The browser must never send a request to a private address, redirects included.

Uses a local Chromium (skipped without one, as in CI) and a local server that plays both
a public site (public.test) and a private one (private.test).
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from schema_extractor import egress, extractor

PAGES = {
    "/plain": "<p>a plain public page</p>",
    "/script": "<p>script page</p><script>fetch('/to-private').catch(() => {});</script>",
    "/tracker": "<p>article with a dead tracker</p><img src='/pixel'>",
    "//files/report.html": "<p>double slash report</p>",
    "/webrtc": ("<p id=out>?</p><script>document.getElementById('out').textContent = "
                "'webrtc:' + typeof RTCPeerConnection + typeof webkitRTCPeerConnection;</script>"),
    "/late": ("<p>leaving</p><script>addEventListener('DOMContentLoaded', () => "
              "{ location = 'http://other.test:' + location.port + '/plain'; });</script>"),
    "/form": ("<form method=post action='/post-to-private'><input name=a value=drop></form>"
              "<script>document.forms[0].submit()</script>"),
}


@pytest.fixture
def site(monkeypatch):
    hits: list[tuple[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self):
            # The raw request line: http.server collapses a leading "//" in self.path.
            self.path = self.requestline.split(" ")[1]
            hits.append((self.headers.get("Host", "").split(":")[0], self.path))
            port = self.server.server_address[1]
            if self.path == "/pixel":
                self.send_response(302)
                self.send_header("Location", "http://tracker.dead.invalid/p.gif")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path in ("/start", "/to-private", "/post-to-private"):
                self.send_response(307 if self.path == "/post-to-private" else 302)
                self.send_header("Location", f"http://private.test:{port}/secret")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = f"<html><body>{PAGES.get(self.path, '<p>internal secret</p>')}</body></html>"
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    async def resolve_all(host, port):
        if host == "public.test":
            return ["127.0.0.1"]
        if host.endswith(".invalid"):
            raise egress.UnresolvableHost(f"Unable to resolve URL host {host!r}")
        raise ValueError(f"URL host {host!r} resolves to a non-public IP address")

    async def resolve(host, port):
        return (await resolve_all(host, port))[0]

    monkeypatch.setattr(egress, "public_addresses", resolve_all)
    monkeypatch.setattr(extractor, "public_address", resolve)
    monkeypatch.setattr(extractor, "_validate_url", lambda url: url)
    yield f"http://public.test:{httpd.server_address[1]}", hits
    httpd.shutdown()


async def _chromium_or_skip():
    from playwright.async_api import async_playwright

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch()
            await browser.close()
    except Exception as exc:  # no browser installed (as in CI)
        pytest.skip(f"Chromium is not available: {exc}")


def _private_hits(hits):
    return [hit for hit in hits if hit[0] == "private.test"]


@pytest.mark.asyncio
async def test_pages_on_public_hosts_load(site):
    await _chromium_or_skip()
    base, hits = site
    assert "a plain public page" in await extractor.fetch_page(f"{base}/plain")


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/start", "/script", "/form"])
async def test_redirects_to_a_private_host_are_never_sent(site, path):
    """A page redirect, a script request that redirects, and a POST that redirects (307)."""
    await _chromium_or_skip()
    base, hits = site
    with pytest.raises(RuntimeError, match="Blocked unsafe browser request: .*private.test"):
        await extractor.fetch_page(f"{base}{path}")
    assert _private_hits(hits) == []


@pytest.mark.asyncio
async def test_a_demo_refuses_a_page_that_moved_to_another_site(site, monkeypatch):
    await _chromium_or_skip()
    base, _ = site
    with pytest.raises(RuntimeError, match="moved to public.test"):
        await extractor.fetch_page(f"{base}/plain", allowed_hosts=("www.apple.com",))


@pytest.mark.asyncio
async def test_a_dead_tracker_host_does_not_fail_the_page(site):
    await _chromium_or_skip()
    base, _ = site
    assert "article with a dead tracker" in await extractor.fetch_page(f"{base}/tracker")


@pytest.mark.asyncio
async def test_paths_reach_the_server_unchanged(site):
    await _chromium_or_skip()
    base, hits = site
    content = await extractor.fetch_page(f"{base}//files/report.html")
    assert "double slash report" in content
    assert ("public.test", "//files/report.html") in hits


@pytest.mark.asyncio
async def test_pages_get_no_webrtc(site):
    await _chromium_or_skip()
    base, _ = site
    assert "webrtc:undefinedundefined" in await extractor.fetch_page(f"{base}/webrtc")


@pytest.mark.asyncio
async def test_a_demo_refuses_a_page_that_navigates_off_its_sites_later(site):
    await _chromium_or_skip()
    base, hits = site
    with pytest.raises(RuntimeError, match="^The page moved to other.test"):
        await extractor.fetch_page(f"{base}/late", allowed_hosts=("public.test",))
    assert [hit for hit in hits if hit[0] == "other.test"] == []
