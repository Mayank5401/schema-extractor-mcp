"""The extraction agent.

Fetch a page, extract structured data matching a Pydantic schema, and self-repair when
the output fails validation (empty / invalid -> ModelRetry -> the model tries again).
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from pydantic import BaseModel
from pydantic_ai import Agent, ModelRetry

from .models import get_model
from .schemas import SCHEMAS

SYSTEM_PROMPT = (
    "You extract structured data from web pages. You are given the visible text and the "
    "relevant cleaned HTML of a page. Return ONLY data that is actually present on the "
    "page, matching the required schema. Preserve exact displayed values and units. "
    "If a field is not present, leave it null rather than guessing."
)


def _validate_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("url must be an absolute http:// or https:// URL")
    return url.strip()


async def fetch_page(url: str, max_chars: int = 40_000) -> str:
    """Render a public page and return visible text plus cleaned, relevant HTML."""
    url = _validate_url(url)
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page()
            response = await page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if response is not None and response.status >= 400:
                raise RuntimeError(f"Page fetch failed with HTTP {response.status}: {url}")
            await page.wait_for_timeout(750)
            title = (await page.title()).strip()
            text = await page.inner_text("body")
            html = await page.evaluate(
                """
                () => {
                    document.querySelectorAll(
                        'script, style, noscript, template, svg, canvas, iframe'
                    ).forEach((element) => element.remove());
                    document.querySelectorAll('[aria-hidden="true"]').forEach(
                        (element) => element.remove()
                    );
                    for (const element of document.querySelectorAll('main, article, body')) {
                        if (element) {
                            element.querySelectorAll('[style]').forEach(
                                (child) => child.removeAttribute('style')
                            );
                            element.querySelectorAll('[class]').forEach(
                                (child) => child.removeAttribute('class')
                            );
                        }
                    }
                    const relevant = document.querySelector('main, article');
                    return (relevant || document.body).outerHTML;
                }
                """
            )
        finally:
            await browser.close()

    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    html = re.sub(r">\s+<", "><", html)
    html = re.sub(r"\s{2,}", " ", html).strip()
    blob = f"PAGE TITLE:\n{title}\n\nVISIBLE TEXT:\n{text}\n\nCLEANED HTML:\n{html}"
    return blob[:max_chars]


def _is_missing(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set)):
        return not value or all(_is_missing(item) for item in value)
    if isinstance(value, dict):
        return not value or all(_is_missing(item) for item in value.values())
    return False


def _looks_empty(data: dict) -> bool:
    """Detect wholly missing or recursively empty extraction output."""
    return not data or all(_is_missing(value) for value in data.values())


async def extract(url: str, schema: str = "news", backend: str | None = None) -> BaseModel:
    """Extract `schema` data from `url` using `backend`, with self-repair on failure."""
    if schema not in SCHEMAS:
        raise ValueError(f"Unknown schema {schema!r}. Options: {list(SCHEMAS)}")

    output_type = SCHEMAS[schema]

    agent = Agent(
        get_model(backend),
        output_type=output_type,
        system_prompt=SYSTEM_PROMPT,
        retries=3,  # self-repair: a raised ModelRetry below is fed back and retried
    )

    @agent.output_validator
    def _non_empty(output: BaseModel) -> BaseModel:
        if _looks_empty(output.model_dump()):
            raise ModelRetry(
                "The extraction came back empty. Re-inspect the HTML, locate the repeating "
                "elements that actually hold the data, and extract them again."
            )
        return output

    page = await fetch_page(url)
    result = await agent.run(f"Extract `{schema}` data from this page:\n\n{page}")
    return result.output


if __name__ == "__main__":  # quick manual run: python -m schema_extractor.extractor <url>
    import asyncio
    import sys

    target = sys.argv[1] if len(sys.argv) > 1 else "https://example.com"
    out = asyncio.run(extract(target, schema="news"))
    print(out.model_dump_json(indent=2))
