"""The custom-fields editor in the demo UI."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from pydantic import BaseModel
from streamlit.testing.v1 import AppTest

from schema_extractor.custom import apply_editor_state
from schema_extractor.stats import ExtractionRun, ExtractionStats, ModelCall

APP = str(Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py")


def _stats() -> ExtractionStats:
    return ExtractionStats(model_name="qwen3:8b", setup_seconds=0.1,
                           fetch_steps={"Load page": 2.0}, fetch_seconds=2.0,
                           agent_seconds=3.05, total_seconds=0.0,
                           model_calls=(ModelCall(seconds=3.0, input_tokens=100, output_tokens=10),))


def _app(monkeypatch, calls: list) -> AppTest:
    async def fake(url, *, schema, backend):
        calls.append((url, schema, backend))
        data = {name: None for name in schema.model_fields} if isinstance(schema, type) else {}
        data.update(title="Hello", key_figures=["$1"])
        return ExtractionRun(output=schema.model_validate(data), stats=_stats())

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    return AppTest.from_file(APP, default_timeout=30).run()


def _extract(app: AppTest) -> None:
    next(b for b in app.button if b.label == "Extract structured data").click().run()


def test_custom_fields_build_a_model_and_validate_against_it(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    app.selectbox[0].set_value("custom").run()
    assert not app.exception
    assert any("3 fields, 1 required" in c.value for c in app.caption)

    _extract(app)
    assert not app.exception
    (url, schema, backend), = calls
    assert issubclass(schema, BaseModel)
    assert list(schema.model_fields) == ["title", "summary", "key_figures"]
    assert schema.model_fields["title"].is_required()
    assert any("Validated against CustomSchema" in m.value for m in app.markdown)
    code = "\n".join(c.value for c in app.code)
    assert '"tool": "extract_custom"' in code and "build_model(" in code


def test_invalid_custom_fields_never_call_the_model(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    app.selectbox[0].set_value("custom").run()
    app.session_state["custom_base"] = [{"name": "price", "type": "number"},
                                        {"name": "Price", "type": "text"}]
    app.run()
    assert any("Two fields are named" in c.value for c in app.caption)

    _extract(app)
    assert calls == []
    assert app.error[0].value.startswith("Fix the custom fields first")


def test_changing_custom_fields_marks_the_result_stale(monkeypatch):
    app = _app(monkeypatch, [])
    app.selectbox[0].set_value("custom").run()
    _extract(app)
    app.session_state["custom_base"] = [{"name": "headline", "type": "text"}]
    app.run()
    assert any("Changed since it ran: fields" in w.value for w in app.warning)


def test_editor_state_is_applied_like_streamlit_does():
    base = [{"name": "a", "type": "text"}, {"name": "b", "type": "text"},
            {"name": "c", "type": "text"}]
    state = {"edited_rows": {0: {"type": "number"}, "2": {"name": "see"}},
             "deleted_rows": [1], "added_rows": [{"name": "d", "required": True}]}
    rows = apply_editor_state(base, state)
    assert [(r["name"], r["type"], r["required"]) for r in rows] == [
        ("a", "number", None), ("see", "text", None), ("d", None, True)]
    assert base[0]["type"] == "text"  # the base rows are never changed


def test_reset_brings_back_the_example_fields(monkeypatch):
    app = _app(monkeypatch, [])
    app.selectbox[0].set_value("custom").run()
    app.session_state["custom_base"] = [{"name": "", "type": "text"}]
    app.run()
    assert any("Add at least one field" in c.value for c in app.caption)
    next(b for b in app.button if b.label == "Article").click().run()
    assert any("3 fields, 1 required" in c.value for c in app.caption)
    next(b for b in app.button if b.label == "Product").click().run()
    assert any("3 fields, 1 required" in c.value for c in app.caption)


def _interrupting_app(monkeypatch, calls: list, before_interrupt=None) -> AppTest:
    """The first extraction is interrupted by a rerun, as Streamlit does on a new request."""
    from streamlit.runtime.scriptrunner_utils.exceptions import RerunException
    from streamlit.runtime.scriptrunner_utils.script_requests import RerunData

    async def fake(url, *, schema, backend):
        calls.append(schema)
        if len(calls) == 1:
            if before_interrupt:
                before_interrupt()
            raise RerunException(RerunData())
        data = {name: None for name in schema.model_fields}
        data.update(title="Hello", headline="Hello")
        return ExtractionRun(output=schema.model_validate(data), stats=_stats())

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.selectbox[0].set_value("custom").run()
    return app


def test_a_run_interrupted_by_a_late_edit_runs_again_with_the_edit(monkeypatch):
    """A table edit can reach the server just after the click; it must not be lost."""
    import streamlit as st

    def late_edit():
        st.session_state.custom_base = [{"name": "headline", "type": "text", "required": True}]

    calls: list = []
    app = _interrupting_app(monkeypatch, calls, late_edit)
    _extract(app)
    assert not app.exception
    assert [list(schema.model_fields) for schema in calls] == [
        ["title", "summary", "key_figures"], ["headline"]]
    assert any("Validated against CustomSchema" in m.value for m in app.markdown)


def test_an_interrupted_run_is_reported_not_repeated(monkeypatch):
    """Without changed inputs, repeating could pay twice for one press of Extract."""
    from schema_extractor.ui import INTERRUPTED

    calls: list = []
    app = _interrupting_app(monkeypatch, calls)
    _extract(app)
    assert not app.exception
    assert len(calls) == 1
    assert app.error[0].value == INTERRUPTED
    assert not app.session_state["pending"]


def test_a_rerun_after_the_result_is_stored_does_not_extract_again(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    app.selectbox[0].set_value("custom").run()
    _extract(app)
    assert len(calls) == 1
    app.session_state["pending"] = True  # as if a rerun arrived before pending was cleared
    app.run()
    assert len(calls) == 1
    assert any("Validated against CustomSchema" in m.value for m in app.markdown)


def test_extract_works_again_after_a_result_and_after_an_input_error(monkeypatch):
    """Each press is a new run; an earlier outcome must not swallow later presses."""
    calls: list = []
    app = _app(monkeypatch, calls)
    app.selectbox[0].set_value("custom").run()
    _extract(app)
    app.text_input[0].set_value("https://example.com/other").run()
    _extract(app)
    assert [url for url, _, _ in calls][-1] == "https://example.com/other"
    app.text_input[0].set_value("").run()
    _extract(app)
    assert len(calls) == 2 and app.error[0].value == "Enter a public page URL first."
    app.text_input[0].set_value("https://example.com/third").run()
    _extract(app)
    assert len(calls) == 3 and not app.exception


def test_the_product_preset_builds_a_product_model(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    app.selectbox[0].set_value("custom").run()
    next(b for b in app.button if b.label == "Product").click().run()
    _extract(app)
    (_, schema, _), = calls
    assert list(schema.model_fields) == ["title", "price", "in_stock"]
