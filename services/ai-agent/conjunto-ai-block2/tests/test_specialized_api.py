from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import app
from app.providers.deterministic import DeterministicProvider


def test_specialized_api_serializes_request_id_as_uuid_string(monkeypatch):
    monkeypatch.setenv("AI__INTERNAL_SERVICE_TOKEN", "internal-test")
    monkeypatch.setattr(
        "app.api.specialized.get_provider", lambda: DeterministicProvider()
    )
    get_settings.cache_clear()
    request_id = uuid4()

    try:
        response = TestClient(app).post(
            "/analyze/plan",
            json={
                "request_id": str(request_id),
                "tenant_id": "tenant-test",
                "message": "Summarize the supplied evidence.",
            },
            headers={"Authorization": "Bearer internal-test"},
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    serialized_id = response.json()["request_id"]
    assert isinstance(serialized_id, str)
    assert UUID(serialized_id) == request_id


def test_specialized_api_fails_closed_when_token_is_not_configured(monkeypatch):
    monkeypatch.setenv("AI__INTERNAL_SERVICE_TOKEN", "")
    get_settings.cache_clear()
    try:
        response = TestClient(app).post(
            "/analyze/plan",
            json={
                "request_id": str(uuid4()),
                "tenant_id": "tenant-test",
                "message": "Summarize the supplied evidence.",
            },
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 503


def test_specialized_api_rejects_invalid_internal_token(monkeypatch):
    monkeypatch.setenv("AI__INTERNAL_SERVICE_TOKEN", "internal-test")
    get_settings.cache_clear()
    try:
        response = TestClient(app).post(
            "/analyze/plan",
            json={
                "request_id": str(uuid4()),
                "tenant_id": "tenant-test",
                "message": "Summarize the supplied evidence.",
            },
            headers={"Authorization": "Bearer wrong-token"},
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 403
