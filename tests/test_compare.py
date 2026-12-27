"""The optional side-by-side model comparison."""
from pathlib import Path

import pytest

from schema_extractor.compare import agreement, compare_rows, speed_note

APP = str(Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py")


def test_compare_rows_marks_same_different_and_missing_values():
    rows = compare_rows({"name": "Bulbasaur", "price": 63.0, "in_stock": True, "currency": None},
                        {"name": "Nidoqueen", "price": 63, "in_stock": None, "currency": None},
                        ("Ollama", "Claude"))
    assert [row["Agreement"] for row in rows] == ["Different", "Same", "Only Ollama", "Both empty"]
    assert agreement(rows) == (1, 3)


def test_compare_rows_ignores_case_and_spacing_and_handles_a_failed_side():
    rows = compare_rows({"title": "A  Light in the Attic"}, {"title": "a light in the attic"},
                        ("A", "B"))
    assert rows[0]["Agreement"] == "Same"
    rows = compare_rows({"title": "x"}, None, ("A", "B"))
    assert rows[0]["Agreement"] == "B failed" and rows[0]["B"] == "(failed)"


@pytest.mark.parametrize("a, b, verdict", [
    ("63", "63.0", "Same"), ("£63.00", "£63", "Same"), ("1,200", 1200, "Same"),
    ("63.00", "£63.00", "Different"), ("63", "64", "Different"), ("$2.40", "$2.4", "Same"),
])
def test_numbers_written_as_text_ignore_formatting_but_not_currency(a, b, verdict):
    assert compare_rows({"price": a}, {"price": b}, ("A", "B"))[0]["Agreement"] == verdict


def test_record_lists_are_compared_by_content_not_only_by_length():
    same = compare_rows({"items": [{"h": "A"}, {"h": "B "}]}, {"items": [{"h": "a"}, {"h": "b"}]},
                        ("A", "B"))
    other = compare_rows({"items": [{"h": "A"}, {"h": "B"}]}, {"items": [{"h": "X"}, {"h": "Y"}]},
                         ("A", "B"))
    assert same[0]["Agreement"] == "Same" and other[0]["Agreement"] == "Different"
    assert other[0]["A"] == "2 rows"


def test_speed_note():
    runs = [{"elapsed": 12.0}, {"elapsed": 4.0}]
    assert speed_note(runs, ("Ollama", "Claude")) == "Claude was 3.0× faster (4.0 s vs 12.0 s)."
    assert speed_note([{"elapsed": 4.0}, {"elapsed": 4.2}], ("A", "B")) == "Both took about 4.0 s."


# ---------- the UI ----------

pytest.importorskip("streamlit")

from streamlit.testing.v1 import AppTest  # noqa: E402

from schema_extractor.schemas import Product  # noqa: E402
from schema_extractor.stats import ExtractionRun, ExtractionStats, ModelCall  # noqa: E402

PRODUCTS = {
    "ollama": Product(name="Nidoqueen", price="123.00", currency="GBP", in_stock=True),
    "claude": Product(name="Bulbasaur", price="63.00", currency="GBP", in_stock=True),
    "gemini": Product(name="Bulbasaur", price="63.00", currency="GBP", in_stock=True),
}


def _stats(seconds: float) -> ExtractionStats:
    return ExtractionStats(model_name="m", setup_seconds=0.1, fetch_steps={"Load page": 1.0},
                           fetch_seconds=1.0, agent_seconds=seconds + 0.05, total_seconds=0.0,
                           model_calls=(ModelCall(seconds=seconds, input_tokens=100,
                                                  output_tokens=10),))


def _app(monkeypatch, calls: list, fail: dict | None = None) -> AppTest:
    async def fake(url, *, schema, backend):
        calls.append(backend)
        if fail and backend in fail:
            raise fail[backend]
        return ExtractionRun(output=PRODUCTS[backend], stats=_stats(2.0))

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.selectbox[0].set_value("product").run()
    return app


def _compare_on(app: AppTest) -> AppTest:
    next(t for t in app.toggle if t.label == "Compare with a second model").set_value(True).run()
    return app


def _extract(app: AppTest) -> None:
    next(b for b in app.button if b.label == "Extract structured data").click().run()


def test_comparison_is_off_by_default_and_a_single_model_runs_once(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    assert [s.label for s in app.selectbox] == ["What to extract", "Model"]
    _extract(app)
    assert calls == ["ollama"]
    assert not any("Agree on" in m.value for m in app.markdown)


def test_both_models_run_and_are_compared_field_by_field(monkeypatch):
    calls: list = []
    app = _compare_on(_app(monkeypatch, calls))
    assert app.selectbox[2].label == "Second model" and app.selectbox[2].value == "claude"
    _extract(app)
    assert not app.exception
    assert sorted(calls) == ["claude", "ollama"]
    markdown = [m.value for m in app.markdown]
    assert any("Agree on 2 of 4 filled fields" in m for m in markdown)
    assert any("Ollama (local)" in m for m in markdown) and any("Claude (hosted)" in m for m in markdown)
    table = app.dataframe[-1].value
    assert list(table["Agreement"]) == ["✕ Different", "✕ Different", "✓ Same", "✓ Same"]


def test_one_failing_model_does_not_hide_the_other(monkeypatch):
    calls: list = []
    app = _compare_on(_app(monkeypatch, calls, fail={"claude": RuntimeError("boom")}))
    _extract(app)
    assert not app.exception
    assert any("Failed" in m.value for m in app.markdown)
    assert app.error, "the failed side explains its error"
    assert not any("Agree on" in m.value for m in app.markdown)
    assert any(df.value is not None and "Ollama" in df.value.columns for df in app.dataframe)


def test_the_same_model_twice_is_refused_before_any_call(monkeypatch):
    calls: list = []
    app = _compare_on(_app(monkeypatch, calls))
    app.selectbox[2].set_value("ollama").run()
    _extract(app)
    assert calls == []
    assert app.error[0].value == "Pick two different models to compare."


def test_changing_the_second_model_marks_the_comparison_stale(monkeypatch):
    app = _compare_on(_app(monkeypatch, []))
    _extract(app)
    app.selectbox[2].set_value("gemini").run()
    assert any("Changed since it ran: second model" in w.value for w in app.warning)


def test_turning_comparison_off_returns_to_the_single_model_view(monkeypatch):
    calls: list = []
    app = _compare_on(_app(monkeypatch, calls))
    _extract(app)
    next(t for t in app.toggle if t.label == "Compare with a second model").set_value(False).run()
    assert not any("Agree on" in m.value for m in app.markdown)
    assert [s.label for s in app.selectbox] == ["What to extract", "Model"]
    _extract(app)
    assert calls[-1] == "ollama" and len(calls) == 3



def test_both_models_failing_the_same_way_shows_both_errors(monkeypatch):
    """Two identical recovery buttons used to collide and crash the Result card."""
    from schema_extractor.extractor import PageFetchError

    error = PageFetchError(403, "https://example.com/blocked")
    app = _compare_on(_app(monkeypatch, [], fail={"ollama": error, "claude": error}))
    _extract(app)
    assert not app.exception
    assert len(app.error) == 2
    assert [b.label for b in app.button].count("Try the Apple sample instead") == 2
    app.run()
    assert not app.exception


def test_the_second_model_choice_survives_turning_comparison_off_and_on(monkeypatch):
    calls: list = []
    app = _compare_on(_app(monkeypatch, calls))
    app.selectbox[2].set_value("gemini").run()
    toggle = lambda: next(t for t in app.toggle if t.label == "Compare with a second model")
    toggle().set_value(False).run()
    toggle().set_value(True).run()
    assert app.selectbox[2].value == "gemini"
    _extract(app)
    assert sorted(calls) == ["gemini", "ollama"]


def test_the_same_model_error_goes_away_once_the_models_differ(monkeypatch):
    app = _compare_on(_app(monkeypatch, []))
    app.selectbox[2].set_value("ollama").run()
    _extract(app)
    assert app.error[0].value == "Pick two different models to compare."
    app.selectbox[2].set_value("gemini").run()
    assert not app.error


def test_an_unexpected_error_on_one_side_keeps_the_other_answer(monkeypatch):
    app = _compare_on(_app(monkeypatch, [], fail={"claude": KeyError("x")}))
    _extract(app)
    assert not app.exception
    sides = app.session_state["last_compare"]["sides"]
    assert sides[0]["run"] is not None and sides[1]["error_text"] == "KeyError: 'x'"


def test_the_download_has_plain_error_text(monkeypatch):
    import json

    from schema_extractor.ui import comparison_json

    app = _compare_on(_app(monkeypatch, [], fail={"claude": RuntimeError("bad_page: x.y")}))
    _extract(app)
    data = json.loads(comparison_json(app.session_state["last_compare"]))
    assert data["results"]["claude"] == {"error": "RuntimeError: bad_page: x.y"}
    assert data["results"]["ollama"]["name"] == "Nidoqueen"


def test_two_empty_answers_are_not_shown_as_agreement(monkeypatch):
    async def fake(url, *, schema, backend):
        return ExtractionRun(output=schema.model_validate({}), stats=_stats(1.0))

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.selectbox[0].set_value("custom").run()
    app.session_state["custom_base"] = [{"name": "note", "type": "text"}]
    app.run()
    _compare_on(app)
    _extract(app)
    markdown = [m.value for m in app.markdown]
    assert any("Neither model found any of the fields" in m for m in markdown)
    assert not any("Agree on" in m for m in markdown)
