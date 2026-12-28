"""Model backends.

Swap between a local Ollama model and hosted Claude / Gemini without touching the agent
code. The backend is chosen by name, or by the MODEL_BACKEND env var when name is None.
"""
from __future__ import annotations

import os
from typing import Literal, cast, get_args

from pydantic_ai.models import Model

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high"]
# Thinking models such as Qwen 3 spend most of their time reasoning before they answer,
# which made a 4-field extraction take minutes. Extraction is copying values, not solving
# problems, so local reasoning is off unless OLLAMA_REASONING_EFFORT turns it back on.
DEFAULT_OLLAMA_REASONING: ReasoningEffort = "none"


OutputMode = Literal["native", "tool"]
# Small local models often answer a tool-output request with a page of prose first (Qwen 3
# on long pages: 600-2,000 tokens, 30-100 s, and sometimes a wrong product). Ollama can
# constrain decoding to the schema instead, which removes that and invalid-JSON retries.
DEFAULT_OLLAMA_OUTPUT: OutputMode = "native"


def ollama_output_mode() -> OutputMode:
    """Read OLLAMA_OUTPUT_MODE: 'native' (schema-constrained JSON) or 'tool' (tool calls)."""
    value = os.getenv("OLLAMA_OUTPUT_MODE", DEFAULT_OLLAMA_OUTPUT).strip().lower()
    if value not in get_args(OutputMode):
        raise ValueError(f"OLLAMA_OUTPUT_MODE must be one of: {', '.join(get_args(OutputMode))}")
    return cast(OutputMode, value)


def uses_native_output(model: Model, backend: str | None = None) -> bool:
    """Whether to ask this model for schema-constrained JSON instead of an output tool.

    Only the Ollama backend's OpenAI-compatible model qualifies; hosted models and test
    doubles keep tool output, which they follow reliably.
    """
    from pydantic_ai.models.openai import OpenAIChatModel

    name = (backend or os.getenv("MODEL_BACKEND", "ollama")).lower()
    return (name == "ollama" and isinstance(model, OpenAIChatModel)
            and ollama_output_mode() == "native")


def ollama_reasoning_effort() -> ReasoningEffort | None:
    """Read OLLAMA_REASONING_EFFORT; 'default' leaves the choice to the model."""
    value = os.getenv("OLLAMA_REASONING_EFFORT", DEFAULT_OLLAMA_REASONING).strip().lower()
    if value == "default":
        return None
    if value not in get_args(ReasoningEffort):
        options = ", ".join([*get_args(ReasoningEffort), "default"])
        raise ValueError(f"OLLAMA_REASONING_EFFORT must be one of: {options}")
    return cast(ReasoningEffort, value)


def get_model(backend: str | None = None) -> Model:
    """Return a Pydantic AI model for the chosen backend.

    backend: "ollama" (local, free), "claude" (Anthropic), or "gemini" (Google).
    """
    backend = (backend or os.getenv("MODEL_BACKEND", "ollama")).lower()

    if backend in ("claude", "anthropic"):
        from pydantic_ai.models.anthropic import AnthropicModel

        model_name = os.getenv("CLAUDE_MODEL", "claude-haiku-4-5")
        return AnthropicModel(model_name)

    if backend == "ollama":
        from pydantic_ai.models.openai import OpenAIChatModel, OpenAIChatModelSettings
        from pydantic_ai.providers.openai import OpenAIProvider

        effort = ollama_reasoning_effort()
        return OpenAIChatModel(
            os.getenv("OLLAMA_MODEL", "qwen3:8b"),
            provider=OpenAIProvider(
                base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
                api_key="ollama",  # Ollama ignores the key but the client requires one
            ),
            # Ollama's OpenAI-compatible API honours reasoning_effort (not `think`).
            settings=OpenAIChatModelSettings(openai_reasoning_effort=effort) if effort else None,
        )

    if backend in ("gemini", "google"):
        from pydantic_ai.models.google import GoogleModel

        # Reads GEMINI_API_KEY from the environment.
        return GoogleModel(os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))

    raise ValueError(f"Unknown backend: {backend!r}. Use 'ollama', 'claude', or 'gemini'.")
