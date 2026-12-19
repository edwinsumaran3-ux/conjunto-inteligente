from io import BytesIO
import hashlib
from urllib.error import HTTPError
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.api.deps import AuthContext, get_auth_context
from backend.app.modules.digital_twin.api import cad_agent


def _javascript_json_round_trip(value):
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _javascript_json_round_trip(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_javascript_json_round_trip(item) for item in value]
    return value


def test_proxy_requires_authenticated_tenant():
    test_app = FastAPI()
    test_app.include_router(cad_agent.router, prefix="/api/v1")

    response = TestClient(test_app).post(
        "/api/v1/digital-twin/bim/cad/analyze",
        content=b"0\nEOF\n",
        headers={"X-Filename": "plan.dxf"},
    )

    assert response.status_code == 401


def test_safe_dxf_filename_removes_paths_and_header_characters():
    assert cad_agent._safe_dxf_filename(r"..\plans\Torre central!.dxf") == "Torre_central.dxf"
    assert cad_agent._safe_dxf_filename("\r\nX-Evil: value.dxf") == "X-Evil_value.dxf"


def test_proxy_sends_tenant_scoped_dxf_to_local_agent(monkeypatch):
    tenant_id = str(uuid4())
    forwarded = {}
    expected = {
        "request_id": str(uuid4()),
        "status": "analysis-only",
        "source": {
            "filename": "plan.dxf",
            "sha256": hashlib.sha256(b"0\nEOF\n").hexdigest(),
            "extent_xy": [0.0, 1.0, 1.25, 2.0],
        },
        "agents": [{
            "agent": "cad_drawing_analyst",
            "label": "Analista CAD",
            "status": "analysis-only",
            "requires_human_review": True,
            "professional_validation_required": True,
            "report": "Evidencia analizada.",
        }],
        "warnings": [],
        "ifc_generated": False,
    }

    def fake_post(url, token, tenant, filename, content):
        forwarded.update(url=url, token=token, tenant=tenant, filename=filename, content=content)
        return dict(expected)

    monkeypatch.setenv("CAD_AGENT_URL", "http://cad-agent:8000")
    monkeypatch.setenv("CAD_AGENT_TOKEN", "internal-token")
    monkeypatch.setattr(cad_agent, "_post_to_agent", fake_post)
    test_app = FastAPI()
    test_app.include_router(cad_agent.router, prefix="/api/v1")
    test_app.dependency_overrides[get_auth_context] = lambda: AuthContext(tenant_id, str(uuid4()))

    response = TestClient(test_app).post(
        "/api/v1/digital-twin/bim/cad/analyze",
        content=b"0\nEOF\n",
        headers={"X-Filename": "../../plan.dxf"},
    )

    assert response.status_code == 200
    response_analysis = response.json()
    signature = response_analysis.pop("integrity_signature")
    assert response_analysis == expected
    assert cad_agent.verify_agent_analysis_signature(
        _javascript_json_round_trip(response_analysis),
        "internal-token",
        tenant_id,
        signature,
    )
    assert forwarded == {
        "url": "http://cad-agent:8000/cad-bim/analyze",
        "token": "internal-token",
        "tenant": tenant_id,
        "filename": "plan.dxf",
        "content": b"0\nEOF\n",
    }


def test_agent_analysis_signature_detects_modified_reports():
    analysis = {"request_id": "request-1", "source": {"sha256": "a" * 64}}
    signature = cad_agent.sign_agent_analysis(analysis, "internal-token", "tenant-1")

    assert cad_agent.verify_agent_analysis_signature(
        analysis, "internal-token", "tenant-1", signature,
    )
    assert not cad_agent.verify_agent_analysis_signature(
        {**analysis, "source": {"sha256": "b" * 64}},
        "internal-token",
        "tenant-1",
        signature,
    )
    assert not cad_agent.verify_agent_analysis_signature(
        analysis, "internal-token", "tenant-2", signature,
    )


def test_agent_analysis_signature_ignores_signature_field_and_rejects_non_finite_numbers():
    analysis = {"source": {"extent_xy": [0.0, -0.0, 12.5]}}
    signature = cad_agent.sign_agent_analysis(analysis, "internal-token", "tenant-1")

    assert cad_agent.verify_agent_analysis_signature(
        {**analysis, "integrity_signature": "stale"},
        "internal-token",
        "tenant-1",
        signature,
    )
    assert not cad_agent.verify_agent_analysis_signature(
        {"source": {"extent_xy": [float("nan")]}},
        "internal-token",
        "tenant-1",
        signature,
    )


def test_proxy_preserves_agent_dxf_validation_error(monkeypatch):
    tenant_id = str(uuid4())

    def reject_dxf(*args, **kwargs):
        raise HTTPError(
            "http://cad-agent:8000/cad-bim/analyze",
            422,
            "Unprocessable Entity",
            {},
            BytesIO(b'{"detail":"DXF must be a text file."}'),
        )

    monkeypatch.setenv("CAD_AGENT_URL", "http://cad-agent:8000")
    monkeypatch.setenv("CAD_AGENT_TOKEN", "internal-token")
    monkeypatch.setattr(cad_agent, "_post_to_agent", reject_dxf)
    test_app = FastAPI()
    test_app.include_router(cad_agent.router, prefix="/api/v1")
    test_app.dependency_overrides[get_auth_context] = lambda: AuthContext(tenant_id, str(uuid4()))

    response = TestClient(test_app).post(
        "/api/v1/digital-twin/bim/cad/analyze",
        content=b"0\nEOF\n",
        headers={"X-Filename": "plan.dxf"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "DXF must be a text file."
