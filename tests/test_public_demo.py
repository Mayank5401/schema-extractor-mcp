"""The public demo mode: its settings, the site list, the run limits, and the UI."""
from datetime import date
from pathlib import Path

import pytest

from schema_extractor import public_demo
from schema_extractor.public_demo import DailyBudget, demo_config, host_allowed

DEMO_ENV = ("PUBLIC_DEMO", "PUBLIC_DEMO_BACKENDS", "PUBLIC_DEMO_HOSTS",
            "PUBLIC_DEMO_SESSION_RUNS", "PUBLIC_DEMO_DAILY_RUNS", "PUBLIC_DEMO_SOURCE_URL")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in DEMO_ENV:
        monkeypatch.delenv(name, raising=False)


def test_off_unless_turned_on(monkeypatch):
    assert demo_config() is None
    monkeypatch.setenv("PUBLIC_DEMO", "off")
    assert demo_config() is None
    monkeypatch.setenv("PUBLIC_DEMO", "maybe")
    with pytest.raises(ValueError, match="PUBLIC_DEMO must be one of"):
        demo_config()


def test_defaults_offer_gemini_on_the_sample_sites(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "1")
    config = demo_config()
    assert config.backends == ("gemini",)
    assert config.hosts == public_demo.DEFAULT_HOSTS
    assert (config.session_runs, config.daily_runs) == (10, 200)


def test_settings_are_parsed_and_checked(monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "true")
    monkeypatch.setenv("PUBLIC_DEMO_BACKENDS", " Claude, gemini ,claude")
    monkeypatch.setenv("PUBLIC_DEMO_HOSTS", "*")
    monkeypatch.setenv("PUBLIC_DEMO_SESSION_RUNS", "3")
    config = demo_config()
    assert config.backends == ("claude", "gemini")
    assert config.hosts == ()
    assert config.session_runs == 3
    for name, value, message in [("PUBLIC_DEMO_BACKENDS", "gpt", "unknown model"),
                                 ("PUBLIC_DEMO_DAILY_RUNS", "0", "at least 1"),
                                 ("PUBLIC_DEMO_SESSION_RUNS", "lots", "at least 1")]:
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError, match=message):
            demo_config()
        monkeypatch.delenv(name)


@pytest.mark.parametrize("url, allowed", [
    ("https://news.ycombinator.com/", True),
    ("https://NEWS.ycombinator.com./item?id=1", True),
    ("http://news.ycombinator.com:8080/", True),
    ("https://evil.news.ycombinator.com/", False),  # listed hosts match exactly
    ("https://news.ycombinator.com.evil.example/", False),
    ("https://user@evil.example/news.ycombinator.com", False),
    ("https://[::1/", False),  # unparsable
    ("not a url", False),
])
def test_only_listed_hosts_are_allowed(url, allowed):
    assert host_allowed(url, ("news.ycombinator.com",)) is allowed


def test_an_empty_host_list_allows_any_page():
    assert host_allowed("https://example.com/", ())


def test_the_daily_budget_runs_out_and_resets_the_next_day(monkeypatch):
    budget = DailyBudget(2)
    assert budget.take() and budget.take()
    assert not budget.take() and budget.remaining() == 0

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return date(2099, 1, 1)

    monkeypatch.setattr(public_demo, "date", Tomorrow)
    assert budget.remaining() == 2 and budget.take()


# ---------- the UI in public demo mode ----------

streamlit = pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from schema_extractor.schemas import EarningsSummary  # noqa: E402
from schema_extractor.stats import ExtractionRun, ExtractionStats, ModelCall  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "src/schema_extractor/ui.py")


def _demo_app(monkeypatch, calls: list, **env: str) -> AppTest:
    monkeypatch.setenv("PUBLIC_DEMO", "1")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    async def fake(url, *, schema, backend, **limits):
        calls.append((url, schema, backend))
        assert limits == {"allowed_hosts": demo_config().hosts} or not demo_config().hosts
        stats = ExtractionStats(model_name="gemini", setup_seconds=0.0, fetch_steps={},
                                fetch_seconds=1.0, agent_seconds=1.0, total_seconds=2.0,
                                model_calls=(ModelCall(seconds=1.0, input_tokens=10, output_tokens=5),))
        return ExtractionRun(output=EarningsSummary(company="Apple", revenue="$1"), stats=stats)

    monkeypatch.setattr("schema_extractor.extractor.extract_with_stats", fake)
    public_demo._budgets.clear()  # a fresh daily budget for each test
    return AppTest.from_file(APP, default_timeout=30).run()


def _extract(app: AppTest) -> AppTest:
    return app.button(key="extract").click().run()


def test_the_demo_offers_only_its_models_and_no_comparison(monkeypatch):
    app = _demo_app(monkeypatch, [])
    assert not app.exception
    assert app.selectbox(key="backend").options == ["Gemini (hosted)"]
    assert not [t for t in app.toggle if t.label == "Compare with a second model"]
    assert "Hacker News front page" in app.button_group[0].options
    assert any("10 of 10 runs left" in c.value for c in app.caption)
    assert any("a page from `www.apple.com`, `news.ycombinator.com`" in c.value
               for c in app.caption)


def test_the_demo_refuses_unlisted_sites_without_calling_a_model(monkeypatch):
    calls: list = []
    app = _demo_app(monkeypatch, calls)
    app.text_input(key="url").set_value("https://example.com/").run()
    _extract(app)
    assert calls == []
    assert any("only reads pages on" in e.value for e in app.error)
    assert any("10 of 10 runs left" in c.value for c in app.caption)  # nothing was used


def test_the_demo_runs_a_sample_and_counts_it(monkeypatch):
    calls: list = []
    app = _demo_app(monkeypatch, calls)
    app.button_group[0].set_value("Hacker News front page").run()
    assert app.selectbox(key="schema").value == "news"
    assert [t.value for t in app.toast] == ["Sample loaded. Switched to News headlines to match it."]
    _extract(app)
    assert calls == [("https://news.ycombinator.com/", "news", "gemini")]
    assert any("9 of 10 runs left" in c.value for c in app.caption)


def test_each_visit_and_each_day_have_a_run_limit(monkeypatch):
    calls: list = []
    app = _demo_app(monkeypatch, calls, PUBLIC_DEMO_SESSION_RUNS="1")
    _extract(app)
    app.text_input(key="url").set_value(
        "https://www.apple.com/newsroom/2025/10/apple-reports-fourth-quarter-results/").run()
    _extract(app)
    assert len(calls) == 1
    assert any("used this visit's 1 runs" in e.value for e in app.error)

    calls.clear()  # a new visitor, after the site's daily limit is used up
    monkeypatch.setenv("PUBLIC_DEMO_DAILY_RUNS", "1")
    first = AppTest.from_file(APP, default_timeout=30).run()
    _extract(first)
    second = AppTest.from_file(APP, default_timeout=30).run()
    _extract(second)
    assert len(calls) == 1
    assert any("today's run limit" in e.value for e in second.error)


def test_a_missing_key_is_reported_to_the_visitor(monkeypatch):
    app = _demo_app(monkeypatch, [])
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    app.run()
    assert any("site owner needs to add `GEMINI_API_KEY`" in c.value for c in app.caption)


def test_bad_settings_stop_the_app_with_a_clear_error(monkeypatch):
    app = _demo_app(monkeypatch, [], PUBLIC_DEMO_BACKENDS="gpt")
    assert any("Public demo settings" in e.value for e in app.error)
    assert not app.button


def test_the_source_link_appears_only_for_a_web_address(monkeypatch):
    app = _demo_app(monkeypatch, [], PUBLIC_DEMO_SOURCE_URL="https://github.com/example/repo")
    assert [b.url for b in app.get("link_button")] == ["https://github.com/example/repo"]
    app = _demo_app(monkeypatch, [], PUBLIC_DEMO_SOURCE_URL="javascript:alert(1)")
    assert not app.get("link_button")


def test_clearing_streamlit_caches_does_not_reset_the_daily_limit(monkeypatch):
    calls: list = []
    monkeypatch.setenv("PUBLIC_DEMO_DAILY_RUNS", "1")
    app = _demo_app(monkeypatch, calls)
    _extract(app)
    streamlit.cache_resource.clear()  # what a visitor's "clear cache" message does
    streamlit.cache_data.clear()
    second = AppTest.from_file(APP, default_timeout=30).run()
    _extract(second)
    assert len(calls) == 1
    assert any("today's run limit" in e.value for e in second.error)


def test_the_visit_limit_survives_the_theme_reload(monkeypatch):
    calls: list = []
    app = _demo_app(monkeypatch, calls, PUBLIC_DEMO_SESSION_RUNS="1")
    _extract(app)
    app.toggle(key="dark_mode").set_value(True).run()
    reloaded = AppTest.from_file(APP, default_timeout=30)
    reloaded.query_params["run"] = app.query_params["run"]
    reloaded.run()
    assert any("0 of 1 runs left" in c.value for c in reloaded.caption)
    _extract(reloaded)
    assert len(calls) == 1


def test_runs_are_not_used_for_addresses_the_extractor_refuses(monkeypatch):
    calls: list = []
    app = _demo_app(monkeypatch, calls)
    app.text_input(key="url").set_value("https://user@www.apple.com/").run()
    _extract(app)
    assert calls == [("https://user@www.apple.com/", "earnings", "gemini")]  # it fails there
    assert any("10 of 10 runs left" in c.value for c in app.caption)


def test_a_missing_key_refuses_runs_without_using_them(monkeypatch):
    calls: list = []
    app = _demo_app(monkeypatch, calls)
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    _extract(app)
    assert calls == []
    assert any("isn't set up yet" in e.value for e in app.error)
    assert any("10 of 10 runs left" in c.value for c in app.caption)


def test_a_site_list_without_apple_does_not_start_on_the_apple_page(monkeypatch):
    app = _demo_app(monkeypatch, [], PUBLIC_DEMO_HOSTS="news.ycombinator.com")
    assert app.text_input(key="url").value == "https://news.ycombinator.com/"
    assert app.selectbox(key="schema").value == "news"
    assert app.button_group[0].options == ["Hacker News front page"]
    assert not any("Apple" in c.value for c in app.caption)
