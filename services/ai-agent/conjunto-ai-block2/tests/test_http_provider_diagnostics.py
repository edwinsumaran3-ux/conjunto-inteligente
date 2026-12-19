import logging

import httpx
import pytest

from app.providers.http import GeminiProvider, ProviderError


class _MockClient:
    def __init__(self, *, response=None, error=None):
        self.response = response
        self.error = error

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def post(self, url, *, json, headers):
        if self.error:
            raise self.error
        return self.response


def _provider():
    return GeminiProvider(
        api_key="sensitive-api-key",
        model="gemini-2.5-flash",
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
