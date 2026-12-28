from datetime import datetime, timedelta, timezone

import pytest
from pydantic_ai.messages import ModelMessage, ModelRequestAttempt, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from schema_extractor import extractor
from schema_extractor.stats import (
    MAX_REASON_CHARS,
    ExtractionStats,
    ModelCall,
    _fetch_steps,
    collecting_fetch_steps,
    mark_step,
    model_calls,
    retry_reason,
)
from schema_extractor.ui_helpers import seconds_text, timing_rows, timing_summary


def _stats(**overrides) -> ExtractionStats:
    values = dict(
        model_name="claude-haiku-4-5-20251001",
        setup_seconds=0.0,
        fetch_steps={"Start browser": 0.35, "Load page": 1.1, "Let page settle": 0.75},
        fetch_seconds=2.2,
        agent_seconds=13.1,
        total_seconds=15.3,
        model_calls=(ModelCall(seconds=12.9, input_tokens=11_683, output_tokens=1_480),),
    )
    values.update(overrides)
    return ExtractionStats(**values)


@pytest.mark.asyncio
async def test_extract_with_stats_reports_each_call_and_why_it_was_retried(monkeypatch):
    answers = iter(
        [
            {"company": "", "headline": "Results"},  # fails Pydantic validation
            {"company": " ", "headline": " "},  # valid but empty: ModelRetry
            {"company": "Tesla", "headline": "Quarterly Results"},
        ]
    )

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args=next(answers))])

    async def fake_page(url: str) -> str:
        return "Fixture page"

    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.setattr(extractor, "fetch_page", fake_page)
    monkeypatch.setattr(extractor, "get_model", lambda backend: FunctionModel(respond))

    run = await extractor.extract_with_stats(
        "https://example.com", schema="investor_release", backend="test"
    )
    stats = run.stats

    assert run.output.company == "Tesla"
    assert len(stats.model_calls) == 3
    assert stats.retries == 2
    first, second, third = stats.model_calls
    assert first.retry_reason is None
    assert second.retry_reason.startswith("Failed validation, company:")
    assert "came back empty" in third.retry_reason
    assert all(call.seconds is not None and call.seconds >= 0 for call in stats.model_calls)
    assert stats.input_tokens > 0 and stats.output_tokens > 0
    assert stats.fetch_steps == {}  # the fake fetch records no browser steps
    assert stats.total_seconds >= stats.fetch_seconds + stats.model_seconds
    assert _fetch_steps.get() is None


@pytest.mark.asyncio
async def test_fetch_page_records_each_browser_step(monkeypatch):
    class Response:
        status = 200

    class Page:
        async def goto(self, url, *, wait_until, timeout):
            return Response()

        async def wait_for_timeout(self, ms):
            assert ms == 750

        async def title(self):
            return "Title"

        async def inner_text(self, selector):
            return "Body text"

        async def evaluate(self, script, include_classes):
            return "<body><p>Body text</p></body>"

    class Context:
        async def add_init_script(self, script):
            assert "RTCPeerConnection" in script

        async def route(self, pattern, handler):
            pass

        async def new_page(self):
            return Page()

    class Browser:
        async def new_context(self):
            return Context()

        async def close(self):
            pass

    class Playwright:
        class chromium:
            @staticmethod
            async def launch(**options):
                return Browser()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc_info):
            pass

    monkeypatch.setattr("playwright.async_api.async_playwright", lambda: Playwright())

    with collecting_fetch_steps() as steps:
        content = await extractor.fetch_page("https://example.com")

    assert "Body text" in content
    assert list(steps) == [
        "Start browser",
        "Load page",
        "Let page settle",
        "Read page content",
        "Close browser",
    ]
    assert all(seconds >= 0 for seconds in steps.values())
    assert _fetch_steps.get() is None

    await extractor.fetch_page("https://example.com")  # not collecting: nothing recorded
    assert len(steps) == 5


def test_mark_step_is_a_no_op_outside_a_collection():
    mark_step("Load page", 0.0)
    assert _fetch_steps.get() is None


def test_retry_reason_summarises_messages_and_validation_errors():
    assert retry_reason("Came back  empty.\n Try again") == "Came back empty. Try again"
    errors = [
        {"type": "missing", "loc": ("items", 0, "title"), "msg": "Field required"},
        {"type": "missing", "loc": ("items", 1, "title"), "msg": "Field required"},
    ]
    assert retry_reason(errors) == "Failed validation, items.0.title: Field required (+1 more)"
    assert len(retry_reason("x" * 500)) == MAX_REASON_CHARS


def test_model_calls_include_failed_attempt_time():
    failed = ModelRequestAttempt(
        model_name="m", outcome="error", timestamp=datetime.now(timezone.utc),
        duration=timedelta(seconds=0.5),
    )
    response = ModelResponse(parts=[], duration=timedelta(seconds=2), failed_attempts=[failed])
    assert model_calls([response])[0].seconds == 2.5
    assert model_calls([ModelResponse(parts=[])])[0].seconds is None


def test_timing_summary_reads_as_one_line():
    assert timing_summary(_stats(), "Claude") == (
        "Page load 2.2 s · Claude 13.1 s · 1 call · 11.7k in / 1.5k out tokens · no retries"
    )
    retried = _stats(
        model_calls=(
            ModelCall(seconds=1.0, input_tokens=10, output_tokens=2),
            ModelCall(seconds=None, input_tokens=0, output_tokens=0, retry_reason="empty"),
        )
    )
    assert timing_summary(retried, "Ollama").endswith("2 calls · 10 in / 2 out tokens · 1 retry")


def test_timing_rows_account_for_the_whole_run():
    rows = timing_rows(_stats(), "Claude")

    assert [row["Step"] for row in rows] == [
        "Model client and agent",
        "Start browser",
        "Load page",
        "Let page settle",
        "Call 1",
        "Pydantic validation and agent overhead",
        "",
    ]
    assert rows[4]["Details"] == "11.7k in / 1.5k out tokens"
    assert rows[4]["Share"] == "84%"
    assert rows[-1] == {"Stage": "Total", "Step": "", "Time": "15.3 s", "Share": "100%",
                        "Details": ""}


def test_timing_rows_show_unmeasured_fetch_time_and_retry_reasons():
    stats = _stats(
        fetch_steps={"Load page": 1.0},
        model_calls=(
            ModelCall(seconds=1.0, input_tokens=5, output_tokens=1),
            ModelCall(seconds=1.0, input_tokens=5, output_tokens=1, retry_reason="came back empty"),
        ),
    )
    rows = timing_rows(stats, "Ollama")

    assert rows[2]["Step"] == "Other (URL check, cleanup)"
    assert rows[2]["Time"] == "1.2 s"
    assert rows[4]["Step"] == "Call 2 (retry)"
    assert rows[4]["Details"].startswith("Retried because: came back empty")
    assert timing_rows(_stats(fetch_steps={}), "Claude")[1]["Step"] == "Fetch page"


def test_seconds_text_switches_to_milliseconds_for_short_steps():
    assert seconds_text(0.034) == "34 ms"
    assert seconds_text(1.25) == "1.2 s"
    assert seconds_text(None) == "—"


@pytest.mark.asyncio
async def test_setup_time_is_part_of_the_total(monkeypatch):
    """Creating the model client (e.g. a first SDK import) must not vanish from the total."""
    import time as clock

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        args = {"company": "Tesla", "headline": "Quarterly Results"}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args=args)])

    def slow_model(backend):
        clock.sleep(0.2)
        return FunctionModel(respond)

    async def fake_page(url: str) -> str:
        return "Fixture page"

    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.setattr(extractor, "fetch_page", fake_page)
    monkeypatch.setattr(extractor, "get_model", slow_model)

    started = clock.perf_counter()
    stats = (await extractor.extract_with_stats("https://example.com", "investor_release")).stats
    elapsed = clock.perf_counter() - started

    assert stats.setup_seconds >= 0.2
    assert stats.total_seconds == pytest.approx(
        stats.setup_seconds + stats.fetch_seconds + stats.agent_seconds
    )
    # Nothing outside the stages is missing: the gap is far below the 0.2 s setup it guards.
    assert elapsed - stats.total_seconds < 0.15


def test_call_seconds_is_unknown_on_pydantic_ai_without_durations():
    """Pydantic AI before 2.55 has no ModelResponse.duration; timing must not crash."""
    from types import SimpleNamespace

    from schema_extractor.stats import _call_seconds

    assert _call_seconds(SimpleNamespace()) is None


def test_run_store_restores_recent_runs_and_drops_the_oldest():
    from schema_extractor.ui_helpers import RunStore

    store = RunStore(capacity=2)
    first = store.put({"n": 1})
    second = store.put({"n": 2})
    assert store.get(first) == {"n": 1}
    assert first != second

    third = store.put({"n": 3})
    assert store.get(first) is None  # oldest dropped
    assert store.get(second) == {"n": 2} and store.get(third) == {"n": 3}
    assert store.get(None) is None and store.get("unknown") is None


async def _earnings_run(monkeypatch, answers):
    answers = iter(answers)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args=next(answers))])

    async def fake_page(url: str) -> str:
        return "Fixture page"

    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)
    monkeypatch.setattr(extractor, "fetch_page", fake_page)
    monkeypatch.setattr(extractor, "get_model", lambda backend: FunctionModel(respond))
    return await extractor.extract_with_stats("https://example.com", "earnings", "test")


@pytest.mark.asyncio
async def test_missing_key_fields_get_one_more_look_then_are_accepted(monkeypatch):
    """A page without earnings data (e.g. a news site) must not burn every retry."""
    only_company = {"company": "Y Combinator"}
    run = await _earnings_run(monkeypatch, [only_company, only_company, only_company])

    assert run.output.company == "Y Combinator"
    assert run.stats.retries == 1
    assert "key fields came back empty: revenue, diluted_eps" in (
        run.stats.model_calls[1].retry_reason)


@pytest.mark.asyncio
async def test_key_field_retry_recovers_fields_the_model_missed(monkeypatch):
    run = await _earnings_run(monkeypatch, [
        {"company": "Apple"},
        {"company": "Apple", "revenue": "$124.3 billion", "diluted_eps": "$2.40"},
    ])
    assert run.output.revenue == "$124.3 billion"
    assert run.stats.retries == 1


@pytest.mark.asyncio
async def test_some_key_fields_present_needs_no_retry(monkeypatch):
    """Apple's release has revenue and EPS but no net income: no extra model call."""
    run = await _earnings_run(monkeypatch, [{"company": "Apple", "revenue": "$124.3 billion"}])
    assert run.stats.retries == 0
