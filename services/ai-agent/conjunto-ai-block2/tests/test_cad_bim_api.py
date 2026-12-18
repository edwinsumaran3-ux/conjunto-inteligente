import hashlib
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fastapi import FastAPI

from app.api.cad_bim import _compact_evidence, extract_dxf_evidence
from app.core.config import get_settings
from app.api.cad_bim import router as cad_bim_router

app = FastAPI()
app.include_router(cad_bim_router)


DXF_SAMPLE = b"""0
SECTION
2
HEADER
9
$INSUNITS
70
4
0
ENDSEC
0
SECTION
2
ENTITIES
0
LINE
8
A-WALL
10
0
20
1
11
2
21
3
0
TEXT
8
A-ANNO
1
Wall label
10
1
20
2
0
ENDSEC
0
EOF
"""


def test_extract_dxf_evidence_reports_units_layers_and_entities():
    evidence = extract_dxf_evidence(DXF_SAMPLE)

    assert evidence["units"] == "millimetres"
    assert evidence["entity_count"] == 2
    assert evidence["entity_types"] == {"LINE": 1, "TEXT": 1}
    assert evidence["layers"][0]["name"] == "A-ANNO"
    assert evidence["text_labels"] == ["Wall label"]
    assert evidence["coordinate_extent"] == {
        "x_min": 0.0,
        "x_max": 2.0,
        "y_min": 1.0,
        "y_max": 3.0,
    }


def test_extract_dxf_evidence_uses_declared_ansi_codepage():
    dxf = DXF_SAMPLE.replace(
        b"9\n$INSUNITS\n70\n4",
        b"9\n$DWGCODEPAGE\n3\nANSI_1252\n9\n$INSUNITS\n70\n4",
    ).replace(b"Wall label", b"Wall \x8d label")

    evidence = extract_dxf_evidence(dxf)

    assert evidence["entity_count"] == 2
    assert evidence["text_labels"] == ["Wall \ufffd label"]
    assert any("replacement characters" in warning for warning in evidence["warnings"])


def test_extract_dxf_evidence_rejects_missing_entity_section():
    with pytest.raises(ValueError, match="ENTITIES"):
        extract_dxf_evidence(b"0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n")


def test_compact_evidence_bounds_repeated_model_context():
    evidence = extract_dxf_evidence(DXF_SAMPLE)
    evidence["entity_types"] = {f"TYPE_{i}": i for i in range(12)}
    evidence["layers"] = [
        {"name": f"LAYER_{i}_" + "X" * 40, "entity_count": i, "types": {}}
        for i in range(20)
    ]
    evidence["text_labels"] = ["label " + "X" * 80 for _ in range(20)]

    compact = _compact_evidence(evidence)

    assert compact["entity_count"] == evidence["entity_count"]
    assert len(compact["entity_types"]) == 4
    assert len(compact["layers"]) == 6
    assert all(len(layer.split(":")[0]) == 24 for layer in compact["layers"])
    assert len(compact["text_labels"]) == 4
    assert all(len(label) == 48 for label in compact["text_labels"])


def test_cad_bim_endpoint_requires_internal_authorization(monkeypatch):
    monkeypatch.setenv("AI__INTERNAL_SERVICE_TOKEN", "internal-test")
    get_settings.cache_clear()
    try:
        response = TestClient(app).post(
            "/cad-bim/analyze",
            content=DXF_SAMPLE,
            headers={
                "X-Filename": "plan.dxf",
                "X-Tenant-ID": str(uuid4()),
            },
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 401


def test_cad_bim_endpoint_fails_closed_when_token_is_not_configured(monkeypatch):
    monkeypatch.setenv("AI__INTERNAL_SERVICE_TOKEN", "")
    get_settings.cache_clear()
    try:
        response = TestClient(app).post(
            "/cad-bim/analyze",
            content=DXF_SAMPLE,
            headers={
                "X-Filename": "plan.dxf",
                "X-Tenant-ID": str(uuid4()),
            },
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 503


def test_cad_bim_endpoint_runs_review_gated_agents(monkeypatch):
    monkeypatch.setenv("AI__INTERNAL_SERVICE_TOKEN", "internal-test")
    monkeypatch.setattr("app.api.cad_bim.get_provider", lambda: FakeProvider())
    get_settings.cache_clear()
    try:
        response = TestClient(app).post(
            "/cad-bim/analyze",
            content=DXF_SAMPLE,
            headers={
                "Authorization": "Bearer internal-test",
                "X-Filename": "plan.dxf",
                "X-Tenant-ID": str(uuid4()),
            },
        )
    finally:
        get_settings.cache_clear()

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "analysis-only"
    assert body["ifc_generated"] is False
    assert body["professional_validation_required"] is True
    assert body["professional_validation_status"] == "PENDING_PROFESSIONAL_VALIDATION"
    assert body["source"]["sha256"] == hashlib.sha256(DXF_SAMPLE).hexdigest()
    assert len(body["agents"]) == 4
    assert len({agent["agent"] for agent in body["agents"]}) == 4
    assert all(agent["requires_human_review"] for agent in body["agents"])
    assert all(agent["professional_validation_required"] for agent in body["agents"])
    assert all(agent["professional_validation_status"] == "PENDING_PROFESSIONAL_VALIDATION" for agent in body["agents"])
    assert all(agent["report"] == "Evidence-based draft." for agent in body["agents"])


class FakeProvider:
    name = "test-provider"

    async def generate(self, *, system, user, context=None):
        return {"text": "Evidence-based draft.", "provider": self.name, "model": "test"}
