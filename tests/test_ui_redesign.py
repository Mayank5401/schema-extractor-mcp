"""Behaviour of the redesigned demo UI and its pure style/error helpers."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit")

from pydantic_ai.exceptions import UnexpectedModelBehavior
from streamlit.testing.v1 import AppTest

from schema_extractor.schemas import EarningsSummary
from schema_extractor.stats import ExtractionRun, ExtractionStats, ModelCall
from schema_extractor.ui_errors import MISSING_SCHEME, describe_error, needs_scheme
from schema_extractor.ui_helpers import changed_settings, join_words, repair_story
from schema_extractor.ui_style import page_css, timing_bar_html, timing_segments

APP = str(Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py")


def _stats(*calls: ModelCall) -> ExtractionStats:
    calls = calls or (ModelCall(seconds=3.0, input_tokens=100, output_tokens=10),)
    return ExtractionStats(model_name="qwen3:8b", setup_seconds=0.1,
                           fetch_steps={"Load page": 2.0}, fetch_seconds=2.0,
                           agent_seconds=sum(c.seconds or 0 for c in calls) + 0.05,
                           total_seconds=0.0, model_calls=calls)


def _app(monkeypatch, calls: list, stats: ExtractionStats | None = None) -> AppTest:
    async def fake(url, *, schema, backend):
        calls.append((url, schema, backend))
        return ExtractionRun(output=EarningsSummary(company="Apple", revenue="$1"),
                             stats=stats or _stats())

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    return AppTest.from_file(APP, default_timeout=30).run()


def test_typing_a_url_and_pressing_extract_at_once_uses_the_new_url(monkeypatch):
    """Locking inputs with disabled= during a run made Streamlit drop the typed value."""
    calls: list = []
    app = _app(monkeypatch, calls)
    app.text_input[0].set_value("https://example.com/new-page")
    app.button[0].click().run()

    assert not app.exception
    assert calls == [("https://example.com/new-page", "earnings", "ollama")]


def test_address_without_scheme_offers_a_fix_and_never_calls_the_model(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    app.text_input[0].set_value("example.com/page")
    app.button[0].click().run()

    assert calls == []
    assert app.error[0].value == MISSING_SCHEME
    fix = next(b for b in app.button if b.label.startswith("Use "))
    fix.click().run()
    assert app.text_input[0].value == "https://example.com/page"


def test_stale_result_names_what_changed(monkeypatch):
    calls: list = []
    app = _app(monkeypatch, calls)
    app.button[0].click().run()
    app.selectbox[1].set_value("claude").run()

    assert any("Changed since it ran: model" in w.value for w in app.warning)


def test_theme_toggle_is_present_and_does_not_shift_test_indexes(monkeypatch):
    app = _app(monkeypatch, [])
    assert [t.label for t in app.toggle] == ["Dark mode", "Compare with a second model"]
    assert not app.toggle[1].value  # one model unless the user opts in
    assert app.button[0].label == "Extract structured data"
    assert app.selectbox[0].value == "earnings" and app.selectbox[1].value == "ollama"


def test_self_repair_is_shown_as_a_badge_and_a_story(monkeypatch):
    stats = _stats(ModelCall(seconds=2.0, input_tokens=100, output_tokens=10),
                   ModelCall(seconds=2.0, input_tokens=120, output_tokens=12,
                             retry_reason="The extraction came back empty."))
    app = _app(monkeypatch, [], stats)
    app.button[0].click().run()

    assert any("Self-repaired · 1 retry" in m.value for m in app.markdown)  # st.badge is Markdown
    assert any("Self-repair kicked in" in i.value for i in app.info)


def test_needs_scheme_only_flags_bare_addresses():
    assert needs_scheme("example.com/page")
    assert not needs_scheme("https://example.com")
    assert not needs_scheme("ftp://example.com")  # wrong scheme: the URL guard explains it
    assert not needs_scheme("   ")


def test_self_repair_giving_up_is_explained():
    view = describe_error(UnexpectedModelBehavior("Exceeded maximum output retries (3)"),
                          "ollama", "earnings")
    assert view.message.startswith("Self-repair gave up after 3 retries")
    assert "Earnings report" in view.message


def test_private_address_and_unknown_host_errors_are_plain_language():
    assert "private or local network" in describe_error(
        ValueError("URL host 'x' resolves to a non-public IP address"), "ollama", "news").message
    assert "Couldn't find the website nope\\.invalid" in describe_error(
        ValueError("Unable to resolve URL host 'nope.invalid'"), "ollama", "news").message


def test_timing_segments_mark_rejected_and_accepted_calls():
    stats = _stats(ModelCall(seconds=2.0, input_tokens=1, output_tokens=1),
                   ModelCall(seconds=3.0, input_tokens=1, output_tokens=1, retry_reason="x"))
    segments = timing_segments(stats)
    # Setup is part of the page load and validation part of the accepted call: no slivers.
    assert [s.kind for s in segments] == ["fetch", "rejected", "accepted"]
    assert sum(s.seconds for s in segments) == pytest.approx(stats.setup_seconds
                                                              + stats.fetch_seconds
                                                              + stats.agent_seconds)
    bar = timing_bar_html(segments)
    assert 'role="img"' in bar and 'title="Call 1 ✕' in bar and 'title="Call 2 ✓' in bar
    assert "call 1 rejected 2.0 seconds" in bar and "se-legend" in bar
    compact = timing_bar_html(segments, compact=True)
    assert "se-legend" not in compact and "Call 1" not in compact.split("title=")[0]


def test_page_css_follows_the_theme_and_locks_inputs_while_running():
    assert "light-dark(" in page_css(None)
    assert "light-dark(" not in page_css("dark")
    assert "#0B0D14" in page_css("dark") and "#F6F7FB" in page_css("light")
    assert "pointer-events: none" in page_css("light", running=True)
    assert "dashed" in page_css("light", stale=True)


def test_small_text_helpers():
    assert changed_settings(("u", "s", "m"), ("u", "x", "y")) == ["schema", "model"]
    assert join_words(["page", "schema", "model"]) == "page, schema and model"
    stats = _stats(ModelCall(seconds=1, input_tokens=1, output_tokens=1),
                   ModelCall(seconds=1, input_tokens=1, output_tokens=1, retry_reason="empty."))
    assert repair_story(stats).endswith("call 2 passed validation.")
    assert repair_story(_stats()) is None


def test_mostly_empty_result_is_not_reported_as_a_clean_pass(monkeypatch):
    async def fake(url, *, schema, backend):
        return ExtractionRun(output=EarningsSummary(company="Y Combinator"), stats=_stats())

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.text_input[0].set_value("https://news.ycombinator.com/")
    app.button[0].click().run()

    badges = " ".join(m.value for m in app.markdown)
    assert "Mostly empty · 1 of 6 fields found" in badges
    assert "Passed on first try" not in badges
    assert any("may not contain Earnings report data" in c.value for c in app.caption)


def test_an_error_is_dropped_once_the_settings_it_was_for_change(monkeypatch):
    from schema_extractor.extractor import PageFetchError

    async def fail(url, *, schema, backend):
        raise PageFetchError(403, url)

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fail)
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.button[0].click().run()
    assert "blocks automated browsers" in app.error[0].value

    app.text_input[0].set_value("https://b.example/y").run()
    assert not app.error  # an error about the old page must not sit next to the new one


def test_input_error_disappears_when_the_address_is_fixed_by_hand(monkeypatch):
    app = _app(monkeypatch, [])
    app.text_input[0].set_value("example.com")
    app.button[0].click().run()
    assert app.error[0].value == MISSING_SCHEME

    app.text_input[0].set_value("https://good.example/").run()
    assert not app.error
    assert not [b for b in app.button if b.label.startswith("Use ")]


def test_only_retry_exhaustion_is_called_self_repair_giving_up():
    other = describe_error(UnexpectedModelBehavior("Received empty model response"),
                           "ollama", "earnings")
    assert other.message.startswith("Extraction failed: Received empty model response")


def test_ollama_status_treats_odd_replies_as_not_ready(monkeypatch):
    import io
    import json as json_lib

    from schema_extractor import ui_helpers

    for body in ({"data": None}, {"data": 3}, [1, 2], {"data": [{"id": ["x"]}, "y"]}):
        monkeypatch.setattr(ui_helpers.urllib.request, "urlopen",
                            lambda *a, body=body, **k: io.BytesIO(json_lib.dumps(body).encode()))
        assert ui_helpers.ollama_status("http://x/v1", "qwen3:8b") in ("down", "missing_model")


def test_repair_story_uses_a_few_plain_words_per_rejected_call():
    from schema_extractor.stats import EMPTY_RETRY, key_fields_retry, retry_reason

    stats = _stats(
        ModelCall(seconds=2.0, input_tokens=1, output_tokens=1),
        ModelCall(seconds=2.0, input_tokens=1, output_tokens=1,
                  retry_reason=retry_reason([{"loc": ("company",),
                                              "msg": "Input should be a valid string"}])),
        ModelCall(seconds=2.0, input_tokens=1, output_tokens=1,
                  retry_reason=retry_reason(key_fields_retry(["revenue", "diluted_eps"]))),
        ModelCall(seconds=2.0, input_tokens=1, output_tokens=1, retry_reason=EMPTY_RETRY),
    )
    story = repair_story(stats)
    assert "Call 1 was rejected: Company\\: input should be a valid string." in story
    assert "Call 2 was rejected: Revenue and Diluted EPS came back empty." in story
    assert "Call 3 was rejected: the answer was empty." in story
    assert "Look through" not in story and "…" not in story


def test_long_retry_reasons_are_cut_at_a_word_boundary():
    from schema_extractor.stats import MAX_REASON_CHARS, retry_reason

    cut = retry_reason("word " * 100)
    assert len(cut) <= MAX_REASON_CHARS and cut.endswith("word…")


def test_results_are_not_repeated_in_toasts(monkeypatch):
    app = _app(monkeypatch, [])
    app.button[0].click().run()
    assert not app.toast


def test_an_error_shows_its_next_step_without_the_idle_explainer(monkeypatch):
    from schema_extractor.extractor import PageFetchError

    async def fake(url, *, schema, backend):
        raise PageFetchError(403, url)

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.button[0].click().run()
    assert "blocks automated browsers" in app.error[0].value
    button = next(b for b in app.button if b.label == "Try the Apple sample instead")
    assert button.proto.type != "tertiary"
    assert not any("What happens when you press" in c.value for c in app.caption)


def test_long_reasons_keep_their_text_when_the_only_space_is_early():
    from schema_extractor.stats import MAX_REASON_CHARS, _truncate

    cut = _truncate("Invalid JSON: " + "x" * 300)
    assert len(cut) == MAX_REASON_CHARS and cut.endswith("x…")
    assert _truncate("." * 300).endswith("…") and len(_truncate("." * 300)) > 1


def test_the_url_hint_offers_samples_only_when_they_are_shown():
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.selectbox(key="schema").set_value("custom").run()
    captions = [c.value for c in app.caption]
    assert "Paste any public http(s) page." in captions
    assert not any("pick a sample" in c for c in captions)
