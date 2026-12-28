import sys
import socket
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from pydantic import ValidationError

from schema_extractor import extractor
from schema_extractor import server
from schema_extractor.schemas import (
    SCHEMAS,
    EarningsSummary,
    FinancialTable,
    InvestorRelease,
    NewsList,
)


def test_schema_registry():
    assert "news" in SCHEMAS
    assert SCHEMAS["news"] is NewsList
    assert {"investor_release", "earnings", "financial_table"} <= set(SCHEMAS)


def test_real_schemas_validate_content():
    release = InvestorRelease(
        company="Tesla",
        headline="Tesla Reports Record Quarterly Revenue",
        published_date="January 29, 2025",
    )
    assert release.company == "Tesla"

    earnings = EarningsSummary(company="Apple", period="Q1 2025", revenue="$124.3 billion")
    assert earnings.currency is None

    table = FinancialTable(title="Consolidated Statements", rows=[{"metric": "Revenue", "value": "$100"}])
    assert table.rows[0].period is None


@pytest.mark.parametrize("payload", [{"company": "", "headline": "Release"}, {"company": "Tesla", "headline": ""}])
def test_real_schema_rejects_empty_required_strings(payload):
    with pytest.raises(ValidationError):
        InvestorRelease.model_validate(payload)


def test_looks_empty():
    assert extractor._looks_empty({"items": []}) is True
    assert extractor._looks_empty({"name": None, "price": None}) is True
    assert extractor._looks_empty({"items": [{"title": "x"}]}) is False
    assert extractor._looks_empty({"items": [{"title": "  "}]} ) is True
    assert extractor._looks_empty({"name": "", "price": None}) is True


def test_page_timeout_ms_uses_default_and_environment(monkeypatch):
    monkeypatch.delenv("PAGE_TIMEOUT_MS", raising=False)
    assert extractor._page_timeout_ms() == 30_000

    monkeypatch.setenv("PAGE_TIMEOUT_MS", "5000")
    assert extractor._page_timeout_ms() == 5000


@pytest.mark.parametrize("value", ["invalid", "0", "-1"])
def test_page_timeout_ms_rejects_invalid_values(monkeypatch, value):
    monkeypatch.setenv("PAGE_TIMEOUT_MS", value)
    with pytest.raises(ValueError, match="PAGE_TIMEOUT_MS"):
        extractor._page_timeout_ms()


def test_logfire_tracing_is_disabled_without_token(monkeypatch):
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.setattr(extractor, "_tracing_configured", False)
    extractor._configure_tracing()
    assert extractor._tracing_configured is False


def test_logfire_tracing_excludes_content_and_configures_once(monkeypatch):
    logfire = Mock()
    monkeypatch.setitem(sys.modules, "logfire", logfire)
    monkeypatch.setenv("LOGFIRE_TOKEN", "test-token")
    monkeypatch.setattr(extractor, "_tracing_configured", False)

    extractor._configure_tracing()
    extractor._configure_tracing()

    logfire.configure.assert_called_once_with(
        token="test-token",
        service_name="schema-extractor-mcp",
        send_to_logfire=True,
        console=False,
    )
    logfire.instrument_pydantic_ai.assert_called_once_with(include_content=False)
    assert extractor._tracing_configured is True


@pytest.mark.asyncio
async def test_fetch_page_uses_timeout_and_returns_clear_timeout_error(monkeypatch):
    monkeypatch.setattr(extractor, "_page_timeout_ms", lambda: 1234)

    class Page:
        async def goto(self, url, *, wait_until, timeout):
            assert url == "https://example.com"
            assert wait_until == "domcontentloaded"
            assert timeout == 1234
            raise PlaywrightTimeoutError("navigation timed out")

    class Context:
        async def add_init_script(self, script):
            assert "RTCPeerConnection" in script

        async def route(self, pattern, handler):
            assert pattern == "**/*"
            assert callable(handler)

        async def new_page(self):
            return Page()

    class Browser:
        async def new_context(self):
            return Context()

        async def close(self):
            pass

    class Chromium:
        async def launch(self, **options):
            return Browser()

    class Playwright:
        chromium = Chromium()

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_value, traceback):
            assert exc_type is TimeoutError
            assert exc_value is not None
            assert traceback is not None
            pass

    monkeypatch.setattr(
        "playwright.async_api.async_playwright",
        lambda: Playwright(),
    )

    with pytest.raises(TimeoutError, match="1234 ms"):
        await extractor.fetch_page("https://example.com")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        ValueError("invalid URL"),
        RuntimeError("page fetch failed"),
        TimeoutError("navigation timed out"),
    ],
)
async def test_mcp_tool_returns_expected_errors_as_tool_errors(monkeypatch, error):
    async def fail_extract(url, schema, backend):
        assert url == "https://example.com"
        assert schema == "news"
        assert backend is None
        raise error

    monkeypatch.setattr(server, "extract", fail_extract)

    with pytest.raises(ToolError, match=str(error)):
        await server.extract_structured("https://example.com")


@pytest.mark.asyncio
async def test_mcp_tools_default_to_configured_backend(monkeypatch):
    """Omitting backend must not silently pick a paid hosted model."""
    from pydantic_ai.models.openai import OpenAIChatModel

    from schema_extractor.models import get_model

    seen: list[str | None] = []

    class Result:
        def model_dump(self):
            return {}

    async def record_extract(url, schema, backend):
        seen.append(backend)
        return Result()

    async def record_selectors(url, backend):
        seen.append(backend)
        return Result()

    monkeypatch.setattr(server, "extract", record_extract)
    monkeypatch.setattr(server, "extract_news_using_selectors", record_selectors)

    await server.extract_structured("https://example.com")
    await server.extract_news_with_selectors("https://example.com")

    assert seen == [None, None]
    monkeypatch.setenv("MODEL_BACKEND", "ollama")
    assert isinstance(get_model(seen[0]), OpenAIChatModel)


@pytest.mark.asyncio
async def test_empty_output_is_repaired_on_retry(monkeypatch):
    calls = 0
    message_batches: list[list[ModelMessage]] = []
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal calls
        calls += 1
        message_batches.append(messages)
        values = (
            {"company": " ", "headline": " "}
            if calls == 1
            else {"company": "Tesla", "headline": "Quarterly Results"}
        )
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, args=values)]
        )

    async def fake_page(url: str) -> str:
        assert url == "https://example.com"
        return "Fixture page"

    def fake_model(backend: str) -> FunctionModel:
        assert backend == "test"
        return FunctionModel(respond)

    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.setattr(extractor, "fetch_page", fake_page)
    monkeypatch.setattr(extractor, "get_model", fake_model)

    result = await extractor.extract(
        "https://example.com", schema="investor_release", backend="test"
    )

    assert result.company == "Tesla"
    assert result.headline == "Quarterly Results"
    assert calls == 2
    assert len(message_batches[1]) > len(message_batches[0])
    assert "empty" in str(message_batches[1]).casefold()


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com",
        "http://127.0.0.1",
        "http://10.0.0.1",
        "http://169.254.169.254",
        "http://[::1]",
        "http://[fd00::1]",
        "http://user:password@example.com",
        "http://example.com:invalid",
        "http:///missing-host",
    ],
)
def test_validate_url_rejects_unsafe_urls(url):
    with pytest.raises(ValueError):
        extractor._validate_url(url)


def test_validate_url_accepts_public_http_urls():
    assert extractor._validate_url("https://example.com/news") == "https://example.com/news"
    assert extractor._validate_url("https://8.8.8.8") == "https://8.8.8.8"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("addresses", "should_reject"),
    [
        (["93.184.216.34"], False),
        (["93.184.216.34", "10.0.0.1"], True),
    ],
)
async def test_validate_public_url_checks_all_dns_answers(monkeypatch, addresses, should_reject):
    class FakeLoop:
        async def getaddrinfo(self, host, port, *, type):
            return [
                (socket.AF_INET, type, 0, host, (address, port))
                for address in addresses
            ]

    monkeypatch.setattr(extractor.asyncio, "get_running_loop", lambda: FakeLoop())

    if should_reject:
        with pytest.raises(ValueError, match="non-public"):
            await extractor._validate_public_url("https://example.com")
    else:
        assert await extractor._validate_public_url("https://example.com") == "https://example.com"


@pytest.mark.asyncio
async def test_guard_request_aborts_unsafe_request(monkeypatch):
    class Request:
        url = "http://127.0.0.1"
        frame = None

        def is_navigation_request(self):
            return False

    class FakeRoute:
        request = Request()
        aborted = False
        continued = False

        async def abort(self):
            self.aborted = True

        async def continue_(self):
            self.continued = True

    async def reject_url(url):
        raise ValueError(f"URL host {url} resolves to a non-public IP address")

    route = FakeRoute()
    blocked_requests = []
    monkeypatch.setattr(extractor, "_validate_public_url", reject_url)

    await extractor._guard_request(route, blocked_requests)

    assert route.aborted is True
    assert route.continued is False
    assert blocked_requests == [
        "URL host http://127.0.0.1 resolves to a non-public IP address"
    ]


@pytest.mark.skip(reason="integration: needs Ollama running or ANTHROPIC_API_KEY set")
@pytest.mark.asyncio
async def test_extract_live():
    from schema_extractor.extractor import extract

    out = await extract("https://example.com", schema="news")
    assert out is not None
