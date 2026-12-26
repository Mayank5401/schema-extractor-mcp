"""Run a deterministic, offline demo of the extractor's self-repair retry."""
from __future__ import annotations

import asyncio
import os
from unittest.mock import patch

from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from schema_extractor.extractor import extract


async def main() -> None:
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    os.environ.pop("LOGFIRE_TOKEN", None)
    attempts = 0

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal attempts
        attempts += 1
        assert messages
        values = (
            {"company": " ", "headline": " "}
            if attempts == 1
            else {"company": "Tesla", "headline": "Quarterly Results"}
        )
        return ModelResponse(
            parts=[ToolCallPart(info.output_tools[0].name, args=values)]
        )

    async def fixture_page(url: str) -> str:
        return f"Fixture for {url}"

    def fake_model(backend: str) -> FunctionModel:
        assert backend == "test"
        return FunctionModel(respond)

    with (
        patch("schema_extractor.extractor.fetch_page", fixture_page),
        patch("schema_extractor.extractor.get_model", fake_model),
    ):
        result = await extract(
            "https://example.com", schema="investor_release", backend="test"
        )

    print(result.model_dump_json(indent=2))
    print(f"Model attempts: {attempts}")
    # CI runs this demo: fail loudly unless the blank first answer was actually repaired.
    if attempts != 2:
        raise SystemExit(f"Expected one repair (2 model attempts), got {attempts}.")


if __name__ == "__main__":
    asyncio.run(main())
