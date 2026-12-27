from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest

from schema_extractor.stats import ExtractionRun, ExtractionStats, ModelCall

STATS = ExtractionStats(
    model_name="qwen3:8b",
    setup_seconds=0.0,
    fetch_steps={"Start browser": 0.35, "Load page": 1.1, "Let page settle": 0.75},
    fetch_seconds=2.2,
    agent_seconds=40.0,
    total_seconds=42.2,
    model_calls=(ModelCall(seconds=39.9, input_tokens=4_418, output_tokens=142),),
)


def test_demo_ui_starts_with_local_earnings_example():
    app_path = Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run()

    assert not app.exception
    assert app.title[0].value == "Schema Extractor"
    assert app.text_input[0].value.startswith("https://www.apple.com/")
    assert app.selectbox[0].value == "earnings"
    assert app.selectbox[1].value == "ollama"


def _submit_with_error(monkeypatch, error: Exception) -> AppTest:
    async def failing_extract(*args, **kwargs):
        raise error

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", failing_extract)
    app_path = Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run()
    app.button[0].click().run()
    assert not app.exception
    return app


def test_demo_ui_explains_unreachable_ollama(monkeypatch):
    from pydantic_ai.exceptions import ModelAPIError

    app = _submit_with_error(monkeypatch, ModelAPIError("qwen3:8b", "Connection error."))

    assert "ollama serve" in app.error[0].value


def test_demo_ui_shows_model_http_errors_as_is(monkeypatch):
    from pydantic_ai.exceptions import ModelHTTPError

    error = ModelHTTPError(404, "qwen3:8b", body="model not found")
    app = _submit_with_error(monkeypatch, error)

    assert app.error[0].value.startswith("Extraction failed:")
    assert "ollama serve" not in app.error[0].value


def test_demo_ui_explains_sites_that_block_automated_browsers(monkeypatch):
    from schema_extractor.extractor import PageFetchError

    app = _submit_with_error(monkeypatch, PageFetchError(403, "https://blocked.example/"))

    assert "blocks automated browsers (HTTP 403)" in app.error[0].value


def test_demo_ui_shows_other_page_http_errors_as_is(monkeypatch):
    from schema_extractor.extractor import PageFetchError

    app = _submit_with_error(monkeypatch, PageFetchError(404, "https://missing.example/"))

    assert app.error[0].value.startswith("Extraction failed: Page fetch failed with HTTP 404")


def _app_with_result(monkeypatch, result, stats=None) -> tuple[AppTest, list]:
    calls = []

    async def fake_extract(url, *, schema, backend):
        calls.append((url, schema, backend))
        return ExtractionRun(output=result, stats=stats or STATS)

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake_extract)
    app_path = Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run()
    app.button[0].click().run()
    assert not app.exception
    return app, calls


def test_demo_ui_shows_validated_result_and_marks_it_stale(monkeypatch):
    from schema_extractor.schemas import EarningsSummary

    result = EarningsSummary(company="Apple", revenue="$124.3 billion", diluted_eps="$2.40")
    app, calls = _app_with_result(monkeypatch, result)

    assert calls == [(app.text_input[0].value, "earnings", "ollama")]
    # Only found values get a headline tile; the empty net income stays in the table.
    assert [m.label for m in app.metric] == ["Revenue", "Diluted EPS"]
    assert app.metric[0].value == r"\$124\.3 billion"  # escaped: page text is never Markdown
    assert any("3 of 6 fields filled" in c.value for c in app.caption)
    assert not app.warning

    app.selectbox[1].set_value("claude").run()

    assert len(calls) == 1  # changing settings never calls the model
    assert any("API charges" in c.value for c in app.caption)
    assert any("previous result" in w.value for w in app.warning)


def test_demo_ui_previews_nested_schema_fields():
    app_path = Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run()
    app.selectbox[0].set_value("news").run()

    assert any("items[].title" in c.value for c in app.caption)


def test_demo_ui_sample_pick_fills_url_and_earnings_schema():
    app_path = Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py"
    app = AppTest.from_file(str(app_path), default_timeout=30).run()
    app.selectbox[0].set_value("news").run()
    app.button_group[0].set_value("Apple Q4 FY25").run()

    assert not app.exception
    assert "/2025/10/apple-reports-fourth-quarter-results/" in app.text_input[0].value
    assert app.selectbox[0].value == "earnings"
    assert app.button_group[0].value is None


def test_demo_ui_blank_url_never_calls_the_model(monkeypatch):
    from schema_extractor.schemas import EarningsSummary

    app_path = Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py"
    calls = []

    async def fake_extract(url, *, schema, backend):
        calls.append(url)
        return ExtractionRun(output=EarningsSummary(company="Apple"), stats=STATS)

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake_extract)
    app = AppTest.from_file(str(app_path), default_timeout=30).run()
    app.text_input[0].set_value("   ")
    app.button[0].click().run()

    assert app.error[0].value == "Enter a public page URL first."
    assert calls == []


def test_demo_ui_shows_where_the_time_went(monkeypatch):
    from schema_extractor.schemas import EarningsSummary

    app, _ = _app_with_result(monkeypatch, EarningsSummary(company="Apple"))

    assert any(
        "Page load 2.2 s · Ollama 40.0 s · 1 call · 4.4k in / 142 out tokens · no retries"
        in c.value
        for c in app.caption
    )
    expander = next(e for e in app.expander if e.label == "Timing breakdown")
    table = expander.dataframe[0].value
    assert list(table["Step"]) == [
        "Model client and agent",
        "Start browser",
        "Load page",
        "Let page settle",
        "Call 1",
        "Pydantic validation and agent overhead",
        "",
    ]
    assert any(r"Model: qwen3\:8b" in c.value for c in expander.caption)  # Markdown-escaped


def test_demo_ui_explains_a_self_repair_retry(monkeypatch):
    from schema_extractor.schemas import EarningsSummary

    stats = ExtractionStats(
        model_name="qwen3:8b",
        setup_seconds=0.0,
        fetch_steps={},
        fetch_seconds=1.0,
        agent_seconds=4.0,
        total_seconds=5.0,
        model_calls=(
            ModelCall(seconds=2.0, input_tokens=100, output_tokens=10),
            ModelCall(seconds=2.0, input_tokens=120, output_tokens=12,
                      retry_reason="The extraction came back empty."),
        ),
    )
    app, _ = _app_with_result(monkeypatch, EarningsSummary(company="Apple"), stats)

    assert any("2 calls" in c.value and "1 retry" in c.value for c in app.caption)
    table = next(e for e in app.expander if e.label == "Timing breakdown").dataframe[0].value
    retry = table[table["Step"] == "Call 2 (retry)"]
    assert retry["Details"].iloc[0].startswith("Retried because: The extraction came back empty.")
