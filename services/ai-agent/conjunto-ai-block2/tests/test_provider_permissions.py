import pytest

from app.providers.factory import build_providers
from app.providers.http import OllamaProvider
from app.core.config import get_settings


def test_provider_allowlist_filters_requested_provider(monkeypatch):
    monkeypatch.setenv("AI__LLM_PROVIDER", "deterministic,ollama")
    monkeypatch.setenv("AI__LLM_ALLOWED_PROVIDERS", "deterministic")
    get_settings.cache_clear()
    providers = build_providers()
    assert [p.name for p in providers] == ["deterministic"]
    get_settings.cache_clear()


def test_ollama_is_allowed_without_api_key(monkeypatch):
    monkeypatch.setenv("AI__LLM_PROVIDER", "ollama,deterministic")
    monkeypatch.setenv("AI__LLM_ALLOWED_PROVIDERS", "ollama,deterministic")
    monkeypatch.setenv("AI__OLLAMA_BASE_URL", "http://ollama:11434")
    monkeypatch.setenv("OLLAMA_NUM_PREDICT", "64")
    get_settings.cache_clear()
    providers = build_providers()
    assert [p.name for p in providers] == ["ollama", "deterministic"]
    assert providers[0].num_predict == 64
    get_settings.cache_clear()


def test_gemini_is_available_only_when_selected_and_configured(monkeypatch):
    monkeypatch.setenv("AI__LLM_PROVIDER", "gemini")
    monkeypatch.setenv("AI__LLM_ALLOWED_PROVIDERS", "ollama,gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    get_settings.cache_clear()

    providers = build_providers()

    assert [provider.name for provider in providers] == ["gemini"]
    assert providers[0].model == "gemini-test-model"
    get_settings.cache_clear()


def test_gemini_default_model_is_supported(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    get_settings.cache_clear()
    assert get_settings().gemini_model == "gemini-2.5-flash"
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_ollama_provider_bounds_generation_length(monkeypatch):
    provider = OllamaProvider(
        base_url="http://ollama:11434", model="llama3.2:3b", num_predict=64
    )
    captured = {}

    async def fake_post(url, payload, headers):
        captured.update(url=url, payload=payload, headers=headers)
        return {"response": "Informe breve"}

    monkeypatch.setattr(provider, "_post", fake_post)
    result = await provider.generate(
        system="Analiza evidencia.",
        user="Entrega un resumen.",
        context={"entity_count": 1},
    )

    assert result["text"] == "Informe breve"
    assert captured["payload"]["options"] == {"num_predict": 64}
