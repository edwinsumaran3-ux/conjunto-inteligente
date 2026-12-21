import logging
from unittest.mock import AsyncMock

import httpx
import pytest

from app.providers.http import GeminiProvider, MAX_HTTP_ATTEMPTS, ProviderError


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


class _SequenceClient(_MockClient):
    def __init__(self, responses):
        self.responses = responses
        self.calls = 0

    async def post(self, url, *, json, headers):
        self.calls += 1
        return self.responses.pop(0)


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


def _error_response(status_code, message="sensitive provider response"):
    return httpx.Response(
        status_code,
        json={"error": {"message": message}},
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
    client = _SequenceClient([response])
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)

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
    assert client.calls == 1


@pytest.mark.asyncio
async def test_transient_http_status_retries_and_succeeds(monkeypatch):
    client = _SequenceClient(
        [
            _error_response(503),
            _success_response({"result": "ok"}),
        ]
    )
    sleep = AsyncMock()
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr("app.providers.http.asyncio.sleep", sleep)

    result = await _provider()._post(
        "https://generativelanguage.googleapis.com",
        {},
        {"x-goog-api-key": "sensitive-api-key"},
    )

    assert result == {"result": "ok"}
    assert client.calls == 2
    sleep.assert_awaited_once_with(1.0)


@pytest.mark.asyncio
async def test_transient_http_status_stops_after_bounded_attempts(monkeypatch):
    client = _SequenceClient(
        [_error_response(503) for _ in range(MAX_HTTP_ATTEMPTS)]
    )
    sleep = AsyncMock()
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr("app.providers.http.asyncio.sleep", sleep)

    with pytest.raises(ProviderError):
        await _provider()._post(
            "https://generativelanguage.googleapis.com",
            {},
            {"x-goog-api-key": "sensitive-api-key"},
        )

    assert client.calls == MAX_HTTP_ATTEMPTS
    assert sleep.await_count == MAX_HTTP_ATTEMPTS - 1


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
