import logging

import httpx
import pytest

from app.providers.http import GeminiProvider, ProviderError


class _MockClient:
    def __init__(self, *, response=None, error=None, captured_request=None):
        self.response = response
        self.error = error
        self.captured_request = captured_request

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def post(self, url, *, json, headers):
        if self.error:
            raise self.error
        if self.captured_request is not None:
            self.captured_request["url"] = url
            self.captured_request["payload"] = json
        return self.response


def _provider():
    return GeminiProvider(
        api_key="sensitive-api-key",
        model="gemini-3.5-flash-lite",
    )


def _success_response(body):
    return httpx.Response(
        200,
        json=body,
        request=httpx.Request(
            "POST", "https://generativelanguage.googleapis.com"
        ),
    )


@pytest.mark.asyncio
async def test_http_status_is_logged_without_response_body(monkeypatch, caplog):
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com")
    response = httpx.Response(
        403,
        json={"error": {"message": "sensitive provider response"}},
        request=request,
    )
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: _MockClient(response=response),
    )

    with caplog.at_level(logging.WARNING, logger="app.providers.http"):
        with pytest.raises(ProviderError):
            await _provider()._post(
                "https://generativelanguage.googleapis.com",
                {},
                {"x-goog-api-key": "sensitive-api-key"},
            )

    assert "HTTP 403" in caplog.text
    assert "sensitive provider response" not in caplog.text
    assert "sensitive-api-key" not in caplog.text


@pytest.mark.asyncio
async def test_timeout_type_is_logged_without_exception_details(monkeypatch, caplog):
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com")
    timeout = httpx.ReadTimeout("sensitive timeout details", request=request)
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: _MockClient(error=timeout),
    )

    with caplog.at_level(logging.WARNING, logger="app.providers.http"):
        with pytest.raises(ProviderError):
            await _provider()._post(
                "https://generativelanguage.googleapis.com",
                {},
                {"x-goog-api-key": "sensitive-api-key"},
            )

    assert "timed out (ReadTimeout)" in caplog.text
    assert "sensitive timeout details" not in caplog.text
    assert "sensitive-api-key" not in caplog.text


@pytest.mark.asyncio
async def test_gemini_request_uses_output_limit_and_low_thinking(monkeypatch):
    captured_request = {}
    client = _MockClient(
        response=_success_response(
            {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "analysis"}]},
                        "finishReason": "STOP",
                    }
                ]
            }
        ),
        captured_request=captured_request,
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)

    await _provider().generate(system="system", user="prompt")

    generation_config = captured_request["payload"]["generationConfig"]
    assert generation_config["maxOutputTokens"] == 4096
    assert generation_config["thinkingConfig"] == {"thinkingLevel": "LOW"}


@pytest.mark.asyncio
async def test_empty_gemini_response_logs_finish_reason_without_response_body(
    monkeypatch, caplog
):
    client = _MockClient(
        response=_success_response(
            {
                "candidates": [
                    {
                        "content": {"parts": []},
                        "finishReason": "MAX_TOKENS",
                    }
                ]
            }
        )
    )
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)

    with caplog.at_level(logging.WARNING, logger="app.providers.http"):
        with pytest.raises(ProviderError):
            await _provider().generate(system="system", user="prompt")

    assert "gemini returned no text (finish_reason=MAX_TOKENS)" in caplog.text
    assert "prompt" not in caplog.text
