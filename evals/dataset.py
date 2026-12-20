"""Evaluate earnings extraction against verified public investor-relations releases."""
from __future__ import annotations

import asyncio
import os

from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from schema_extractor.extractor import extract

ExpectedValue = str | tuple[str, ...]

CASES = [
    Case(
        name="apple-fy2025-q1",
        inputs={
            "url": "https://www.apple.com/newsroom/2025/01/apple-reports-first-quarter-results/",
            "schema": "earnings",
        },
        expected_output={
            "company": "Apple",
            "period": ("fiscal 2025 first quarter", "Q1 2025"),
            "revenue": ("124.3 billion",),
            "diluted_eps": ("2.40",),
        },
    ),
    Case(
        name="apple-fy2025-q2",
        inputs={
            "url": "https://www.apple.com/newsroom/2025/05/apple-reports-second-quarter-results/",
            "schema": "earnings",
        },
        expected_output={
            "company": "Apple",
            "period": ("fiscal 2025 second quarter", "Q2 2025"),
            "revenue": ("95.4 billion",),
            "diluted_eps": ("1.65",),
        },
    ),
    Case(
        name="apple-fy2025-q3",
        inputs={
            "url": "https://www.apple.com/newsroom/2025/07/apple-reports-third-quarter-results/",
            "schema": "earnings",
        },
        expected_output={
            "company": "Apple",
            "period": ("fiscal 2025 third quarter", "Q3 2025"),
            "revenue": ("94.0 billion",),
            "diluted_eps": ("1.57",),
        },
    ),
    Case(
        name="apple-fy2025-q4",
        inputs={
            "url": "https://www.apple.com/newsroom/2025/10/apple-reports-fourth-quarter-results/",
            "schema": "earnings",
        },
        expected_output={
            "company": "Apple",
            "period": ("fiscal 2025 fourth quarter", "Q4 2025"),
            "revenue": ("102.5 billion",),
            "diluted_eps": ("1.85",),
        },
    ),
    Case(
        name="nvidia-fy2025-q4",
        inputs={
            "url": (
                "https://investor.nvidia.com/news/press-release-details/2025/"
                "NVIDIA-Announces-Financial-Results-for-Fourth-Quarter-and-Fiscal-2025/"
                "default.aspx"
            ),
            "schema": "earnings",
        },
        expected_output={
            "company": "NVIDIA",
            "period": ("fourth quarter and fiscal 2025", "Q4 FY2025"),
            "revenue": ("39.3 billion",),
            "diluted_eps": ("0.89",),
        },
    ),
]


def _score_expected_fields(
    expected: dict[str, ExpectedValue], output: dict[str, object]
) -> float:
    if not expected:
        return 0.0

    matched = 0
    for field, alternatives in expected.items():
        value = output.get(field)
        if value is None:
            continue
        expected_values = (alternatives,) if isinstance(alternatives, str) else alternatives
        normalized_value = " ".join(str(value).casefold().split())
        if any(
            " ".join(candidate.casefold().split()) in normalized_value
            for candidate in expected_values
        ):
            matched += 1
    return matched / len(expected)


class GoldenValues(Evaluator):
    """Score the fraction of expected field values found in the extraction."""

    async def evaluate(self, ctx: EvaluatorContext) -> float:
        expected = ctx.expected_output or {}
        output = ctx.output or {}
        return _score_expected_fields(expected, output)


def _configured_backends() -> list[str]:
    supported = {"ollama", "claude", "gemini"}
    backends = [
        backend.strip().lower()
        for backend in os.getenv("EVAL_BACKENDS", "ollama").split(",")
        if backend.strip()
    ]
    unsupported = set(backends) - supported
    if not backends or unsupported:
        raise ValueError(
            f"EVAL_BACKENDS must contain one or more of {sorted(supported)}; "
            f"got {backends!r}"
        )
    return backends


async def _run_backend(backend: str) -> None:
    dataset = Dataset(
        name="schema-extractor-public-earnings",
        cases=CASES,
        evaluators=[GoldenValues()],
    )

    async def task(inputs: dict[str, str]) -> dict[str, object]:
        result = await extract(
            inputs["url"],
            schema=inputs["schema"],
            backend=backend,
        )
        return result.model_dump()

    print(f"\n=== backend: {backend} ===")
    report = await dataset.evaluate(task, max_concurrency=1, task_timeout=120)
    report.print()


async def main() -> None:
    for backend in _configured_backends():
        await _run_backend(backend)


if __name__ == "__main__":
    asyncio.run(main())
