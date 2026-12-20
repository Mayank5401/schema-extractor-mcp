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
