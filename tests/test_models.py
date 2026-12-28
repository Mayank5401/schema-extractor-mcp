import pytest
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models.openai import OpenAIChatModel

from schema_extractor.models import get_model


@pytest.mark.parametrize(
    ("backend", "model_type"),
    [
        ("ollama", OpenAIChatModel),
        ("claude", AnthropicModel),
        ("gemini", GoogleModel),
    ],
)
def test_model_factory_uses_supported_pydantic_ai_models(
    backend, model_type, monkeypatch
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert isinstance(get_model(backend), model_type)


def test_model_factory_rejects_unknown_backend():
    with pytest.raises(ValueError, match="Unknown backend"):
        get_model("unknown")


def test_ollama_reasoning_is_off_by_default(monkeypatch):
    """Thinking models (Qwen 3) took minutes per extraction with reasoning on."""
    monkeypatch.delenv("OLLAMA_REASONING_EFFORT", raising=False)
    model = get_model("ollama")
    assert model.settings == {"openai_reasoning_effort": "none"}


def test_ollama_reasoning_can_be_turned_back_on_or_left_to_the_model(monkeypatch):
    monkeypatch.setenv("OLLAMA_REASONING_EFFORT", "Low")
    assert get_model("ollama").settings == {"openai_reasoning_effort": "low"}
    monkeypatch.setenv("OLLAMA_REASONING_EFFORT", "default")
    assert not get_model("ollama").settings


def test_ollama_reasoning_rejects_unknown_levels(monkeypatch):
    monkeypatch.setenv("OLLAMA_REASONING_EFFORT", "off")
    with pytest.raises(ValueError, match="OLLAMA_REASONING_EFFORT must be one of"):
        get_model("ollama")


def test_ollama_uses_schema_constrained_output_by_default(monkeypatch):
    from pydantic_ai.models.function import FunctionModel

    from schema_extractor.models import get_model, uses_native_output

    monkeypatch.delenv("OLLAMA_OUTPUT_MODE", raising=False)
    assert uses_native_output(get_model("ollama"), "ollama")
    # Test doubles and hosted backends keep tool output.
    assert not uses_native_output(FunctionModel(lambda m, i: None), "ollama")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert not uses_native_output(get_model("claude"), "claude")


def test_ollama_output_mode_can_be_switched_back_to_tools(monkeypatch):
    import pytest

    from schema_extractor.models import get_model, ollama_output_mode, uses_native_output

    monkeypatch.setenv("OLLAMA_OUTPUT_MODE", "tool")
    assert not uses_native_output(get_model("ollama"), "ollama")
    monkeypatch.setenv("OLLAMA_OUTPUT_MODE", "json")
    with pytest.raises(ValueError, match="native, tool"):
        ollama_output_mode()


def test_the_extractor_asks_ollama_for_native_output(monkeypatch):
    """The agent gets a NativeOutput spec for Ollama and the plain schema otherwise."""
    import asyncio

    from pydantic_ai import NativeOutput

    from schema_extractor import extractor

    seen = []

    class Stop(Exception):
        pass

    def fake_agent(model, *, output_type, **kwargs):
        seen.append(output_type)
        raise Stop

    monkeypatch.setattr(extractor, "Agent", fake_agent)
    monkeypatch.delenv("OLLAMA_OUTPUT_MODE", raising=False)
    for backend in ("ollama", "claude"):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
        try:
            asyncio.run(extractor.extract_with_stats("https://example.com", "product", backend))
        except Stop:
            pass
    assert isinstance(seen[0], NativeOutput) and not isinstance(seen[1], NativeOutput)
