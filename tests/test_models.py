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
