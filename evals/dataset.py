"""Compare backends over public extraction pages with pydantic-evals."""
from __future__ import annotations

import asyncio
import os

from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from schema_extractor.extractor import extract

CASES = [
    Case(
        name="apple-quarterly-results",
        inputs={
            "url": "https://www.apple.com/newsroom/2025/01/apple-reports-first-quarter-results/",
            "schema": "earnings",
        },
        expected_output={"required_fields": ["company", "period"], "min_values": 1},
    ),
    Case(
        name="microsoft-quarterly-results",
        inputs={
            "url": "https://www.microsoft.com/en-us/Investor/earnings/fy-2025-q1/press-release",
            "schema": "investor_release",
        },
        expected_output={"required_fields": ["company", "headline"], "min_values": 2},
    ),
    Case(
        name="nvidia-press-releases",
        inputs={
            "url": "https://investor.nvidia.com/news-and-events/press-releases/default.aspx",
            "schema": "news",
        },
        expected_output={"required_fields": ["items"], "min_values": 1},
    ),
    Case(
        name="tesla-production-release",
        inputs={
            "url": "https://ir.tesla.com/press-release/tesla-vehicle-production-deliveries-and-deployed-storage",
            "schema": "investor_release",
        },
        expected_output={"required_fields": ["company", "headline"], "min_values": 2},
    ),
    Case(
        name="sec-apple-filing",
        inputs={
            "url": "https://www.sec.gov/Archives/edgar/data/320193/000032019325000077/aapl-20241228.htm",
            "schema": "financial_table",
        },
        expected_output={"required_fields": ["title", "rows"], "min_values": 2},
    ),
]


class RequiredFields(Evaluator):
    """Pass if required fields contain enough usable values."""

    async def evaluate(self, ctx: EvaluatorContext) -> float:
        expected = ctx.expected_output or {}
        required = expected.get("required_fields", [])
        output = ctx.output or {}
        if not all(output.get(field) not in (None, "", []) for field in required):
            return 0.0
        return 1.0


async def task(inputs: dict) -> dict:
    result = await extract(inputs["url"], schema=inputs["schema"])
    return result.model_dump()


async def main() -> None:
    dataset = Dataset(name="schema-extractor-public-pages", cases=CASES, evaluators=[RequiredFields()])
    for backend in ("ollama", "claude"):
        os.environ["MODEL_BACKEND"] = backend
        print(f"\n=== backend: {backend} ===")
        report = await dataset.evaluate(task)
        report.print()


if __name__ == "__main__":
    asyncio.run(main())
