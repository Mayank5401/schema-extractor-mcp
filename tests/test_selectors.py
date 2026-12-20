from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from schema_extractor import selectors
from schema_extractor.schemas import NewsSelectorPlan


class FakeLocator:
    def __init__(self, text: str = "", attribute: str | None = None):
        self.text = text
        self.attribute = attribute
        self.first = self

    async def count(self) -> int:
        return 1

    async def inner_text(self) -> str:
        return self.text

    async def get_attribute(self, name: str) -> str | None:
        assert name == "href"
        return self.attribute


class FakeItem:
    def __init__(self, title: str, href: str, date: str):
        self.values = {
            "css=.title": FakeLocator(title),
            "css=a": FakeLocator(attribute=href),
            "css=.date": FakeLocator(date),
        }

    def locator(self, selector: str) -> FakeLocator:
        return self.values[selector]


class FakeItemList:
    def __init__(self, selector: str):
        self.items = [
            FakeItem("First release", "/first", "June 1, 2025"),
            FakeItem("Second release", "/second", "June 2, 2025"),
        ]
        self.selector = selector

    async def count(self) -> int:
        return len(self.items) if self.selector == "css=.news-card" else 0

    def nth(self, index: int) -> FakeItem:
        return self.items[index]


class FakePage:
    url = "https://example.com/news"

    def locator(self, selector: str) -> FakeItemList:
        return FakeItemList(selector)


def _plan(item_selector: str) -> dict[str, str]:
    return {
        "item_selector": item_selector,
        "title_selector": ".title",
        "link_selector": "a",
        "date_selector": ".date",
    }


def _model(values: list[dict[str, str]]) -> FunctionModel:
    remaining = iter(values)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        assert messages
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, args=next(remaining))]
        )

    return FunctionModel(respond)


@pytest.mark.asyncio
async def test_selector_plan_retries_and_persists_repair(monkeypatch, tmp_path: Path):
    page = FakePage()

    @asynccontextmanager
    async def open_page(url: str):
        assert url == page.url
        yield page

    async def page_content(page, max_chars=40_000, *, include_classes=False):
        assert page.url == "https://example.com/news"
        assert include_classes is True
        return "fixture HTML"[:max_chars], "<main class='news-card'>Fixture</main>"

    cache_path = tmp_path / "selectors.json"
    first_model = _model([_plan(".old-card"), _plan(".news-card")])

    def cache_path_for(url: str) -> Path:
        assert url == page.url
        return cache_path

    def first_model_factory(backend: str) -> FunctionModel:
        assert backend == "test"
        return first_model

    monkeypatch.setenv("LOGFIRE_TOKEN", "")
    monkeypatch.setattr(selectors, "_open_page", open_page)
    monkeypatch.setattr(selectors, "_page_content", page_content)
    monkeypatch.setattr(selectors, "_configure_tracing", lambda: None)
    monkeypatch.setattr(selectors, "_selector_cache_path", cache_path_for)

    monkeypatch.setattr(selectors, "get_model", first_model_factory)

    first = await selectors.extract_news_with_selectors(page.url, backend="test")
    assert first.repaired is False
    assert first.data.items[0].url == "https://example.com/first"
    assert first.data.items[1].title == "Second release"
    assert NewsSelectorPlan.model_validate_json(cache_path.read_text()) == first.selectors

    cache_path.write_text(NewsSelectorPlan(**_plan(".old-card")).model_dump_json())
    repaired_model = _model([_plan(".news-card")])

    def repaired_model_factory(backend: str) -> FunctionModel:
        assert backend == "test"
        return repaired_model

    monkeypatch.setattr(selectors, "get_model", repaired_model_factory)

    repaired = await selectors.extract_news_with_selectors(page.url, backend="test")
    assert repaired.repaired is True
    assert repaired.selectors.item_selector == ".news-card"
    assert NewsSelectorPlan.model_validate_json(cache_path.read_text()) == repaired.selectors

    def unexpected_model(backend: str) -> FunctionModel:
        raise AssertionError(f"Cached selectors should avoid a model call, got {backend}")

    monkeypatch.setattr(selectors, "get_model", unexpected_model)
    cached = await selectors.extract_news_with_selectors(page.url, backend="test")
    assert cached.repaired is False
    assert cached.data.items[0].title == "First release"


def test_selector_cache_is_keyed_without_exposing_url(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("SELECTOR_CACHE_DIR", str(tmp_path))

    path = selectors._selector_cache_path("https://example.com/news?view=all")

    assert path.parent == tmp_path
    assert path.name.endswith(".json")
    assert "example.com" not in path.name
    assert selectors._selector_cache_path("https://example.com/other") != path
