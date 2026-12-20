"""Model backends.

Swap between a local Ollama model and hosted Claude / Gemini without touching the agent
code. The backend is chosen by name, or by the MODEL_BACKEND env var when name is None.
"""
from __future__ import annotations

import os

from pydantic_ai.models import Model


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
        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        return OpenAIChatModel(
            os.getenv("OLLAMA_MODEL", "qwen2.5-coder:7b"),
            provider=OpenAIProvider(
                base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
                api_key="ollama",  # Ollama ignores the key but the client requires one
            ),
        )

    if backend in ("gemini", "google"):
        from pydantic_ai.models.google import GoogleModel

        # Reads GEMINI_API_KEY from the environment.
        return GoogleModel(os.getenv("GEMINI_MODEL", "gemini-1.5-flash"))

    raise ValueError(f"Unknown backend: {backend!r}. Use 'ollama', 'claude', or 'gemini'.")
