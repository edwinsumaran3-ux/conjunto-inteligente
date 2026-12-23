import hashlib
import asyncio
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fastapi import FastAPI

from app.api.cad_bim import (
    MAX_DXF_BYTES,
    _compact_evidence,
    extract_dxf_evidence,
    extract_dxf_evidence_stream,
)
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


def test_extract_dxf_evidence_accepts_utf8_bom():
    evidence = extract_dxf_evidence(b"\xef\xbb\xbf" + DXF_SAMPLE)

    assert evidence["entity_count"] == 2
    assert evidence["entity_types"] == {"LINE": 1, "TEXT": 1}


def test_extract_dxf_evidence_does_not_warn_for_valid_ansi_codepage():
    dxf = DXF_SAMPLE.replace(
        b"9\n$INSUNITS\n70\n4",
        b"9\n$DWGCODEPAGE\n3\nANSI_1252\n9\n$INSUNITS\n70\n4",
    ).replace(b"Wall label", b"Wall \xf1 label")

    evidence = extract_dxf_evidence(dxf)

    assert evidence["text_labels"] == ["Wall \xf1 label"]
    assert not any("replacement characters" in warning for warning in evidence["warnings"])


def test_extract_dxf_evidence_rejects_missing_entity_section():
    with pytest.raises(ValueError, match="ENTITIES"):
        extract_dxf_evidence(b"0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n")


@pytest.mark.parametrize("size_mib", [2, 10, 50, 100])
def test_extract_dxf_evidence_stream_accepts_large_dxf(size_mib):
    header = (
        b"0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n"
        b"0\nENDSEC\n0\nSECTION\n2\nENTITIES\n"
    )
    tail = b"0\nLINE\n8\nP01\n0\nENDSEC\n0\nEOF\n"
    target = size_mib * 1024 * 1024 - len(header) - len(tail)
    comment_chunk_bytes = 64 * 1024
    full_chunks, remainder = divmod(target - 5, comment_chunk_bytes)
    remainder += 5
    comment_chunk = (
        b"999\n" + b"x" * (comment_chunk_bytes - 5) + b"\n"
    )

    async def chunks():
        yield header
        for _ in range(full_chunks):
            yield comment_chunk
        yield b"999\n" + b"x" * (remainder - 5) + b"\n"
        yield tail

    evidence = asyncio.run(extract_dxf_evidence_stream(chunks()))

    assert evidence["source_bytes"] == size_mib * 1024 * 1024
    assert evidence["entity_count"] == 1
    assert evidence["entity_types"] == {"LINE": 1}


def test_extract_dxf_evidence_stream_rejects_over_100_mib():
    comment_chunk = b"999\n" + b"x" * (64 * 1024 - 5) + b"\n"

    async def chunks():
        yield b"0\nSECTION\n2\nENTITIES\n"
        for _ in range(MAX_DXF_BYTES // len(comment_chunk) + 2):
            yield comment_chunk

    with pytest.raises(ValueError, match="exceeds 100 MiB"):
        asyncio.run(extract_dxf_evidence_stream(chunks()))


def test_extract_dxf_evidence_stream_rejects_oversized_lines():
    async def chunks():
        yield b"0\nSECTION\n2\nENTITIES\n999\n"
        yield b"x" * (64 * 1024 + 1)

    with pytest.raises(ValueError, match="line exceeding 64 KiB"):
        asyncio.run(extract_dxf_evidence_stream(chunks()))


def test_extract_dxf_evidence_bounds_layer_names_and_layer_count():
    header = b"0\nSECTION\n2\nENTITIES\n"
    entities = b"".join(
        f"0\nLINE\n8\n{name}\n".encode()
        for name in ["L" * 121, *(f"LAYER_{index}" for index in range(1000))]
    )
    dxf = header + entities + b"0\nENDSEC\n0\nEOF\n"

    evidence = extract_dxf_evidence(dxf)

    assert evidence["entity_count"] == 1001
    assert evidence["entity_types"] == {"LINE": 1001}
    assert len(evidence["layers"]) == 80
    assert any("Layer extraction reached its safety limit" in warning for warning in evidence["warnings"])
    assert any("layer names were truncated" in warning for warning in evidence["warnings"])


def test_compact_evidence_bounds_repeated_model_context():
    evidence = extract_dxf_evidence(DXF_SAMPLE)
    evidence["entity_types"] = {f"TYPE_{i}": i for i in range(12)}
    evidence["layers"] = [
        {"name": f"LAYER_{i}_" + "X" * 40, "entity_count": i, "types": {}}
        for i in range(20)
    ]
    evidence["text_labels"] = ["label " + "X" * 80 for _ in range(40)]

    compact = _compact_evidence(evidence)

    assert compact["entity_count"] == evidence["entity_count"]
    assert len(compact["entity_types"]) == 6
    assert len(compact["layers"]) == 10
    assert all(len(layer.split("=")[0]) == 40 for layer in compact["layers"])
    assert len(compact["text_labels"]) == 40
    assert all(len(label) == 80 for label in compact["text_labels"])


def test_compact_evidence_preserves_openings_furniture_and_mep_layers():
    evidence = {
        "source_format": "DXF",
        "units": "metres",
        "entity_count": 1_000,
        "entity_types": {"LINE": 500, "TEXT": 100, "ARC": 25},
        "layers": [
            {"name": f"A-ANNO-{index}", "entity_count": 100 - index, "types": {"TEXT": 1}}
            for index in range(20)
        ] + [
            {"name": "A-PUERTA", "entity_count": 49, "types": {"ARC": 10, "LINE": 39}},
            {"name": "A-VENTANA", "entity_count": 42, "types": {"LWPOLYLINE": 21, "LINE": 21}},
            {"name": "A-MOBILIARIO", "entity_count": 45, "types": {"LWPOLYLINE": 45}},
            {"name": "A-SANITARIO", "entity_count": 18, "types": {"INSERT": 18}},
            {"name": "E-LUMINARIAS", "entity_count": 12, "types": {"INSERT": 12}},
            {"name": "M-AGUA", "entity_count": 8, "types": {"LINE": 8}},
        ],
        "coordinate_extent": {
            "x_min": 0.0, "x_max": 50.0, "y_min": 0.0, "y_max": 30.0,
        },
        "text_labels": ["P1", "V1", "D1", "WC", "TOMA", "LUMINARIA"],
        "discipline_layer_hints": {
            "architecture": ["A-PUERTA", "A-VENTANA", "A-MOBILIARIO", "A-SANITARIO"],
            "electrical": ["E-LUMINARIAS"],
            "sanitary": ["A-SANITARIO", "M-AGUA"],
        },
        "warnings": [],
    }

    compact = _compact_evidence(evidence)

    layer_names = [layer.split("=")[0] for layer in compact["layers"]]
    assert {
        "A-PUERTA", "A-VENTANA", "A-MOBILIARIO", "A-SANITARIO",
        "E-LUMINARIAS", "M-AGUA",
    }.issubset(layer_names)
    assert any("A-PUERTA=49[ARC=10,LINE=39]" == layer for layer in compact["layers"])
    assert {"P1", "V1", "D1"}.issubset(compact["text_labels"])
    assert "electrical" in compact["disciplines"]
    assert "sanitary" in compact["disciplines"]


def test_extract_dxf_evidence_prioritizes_opening_tags_after_other_labels():
    extra_entities = b"".join(
        (
            b"0\nTEXT\n8\nA-ANNO\n1\nRoom label "
            + str(index).encode("ascii")
            + b"\n10\n0\n20\n0\n"
        )
        for index in range(45)
    )
    dxf = DXF_SAMPLE.replace(
        b"0\nENDSEC\n0\nEOF\n",
        extra_entities
        + b"0\nTEXT\n8\nA-VENTANA\n1\nV12\n10\n0\n20\n0\n"
        + b"0\nTEXT\n8\nA-PUERTA\n1\nP12\n10\n0\n20\n0\n"
        + b"0\nENDSEC\n0\nEOF\n",
    )

    compact = _compact_evidence(extract_dxf_evidence(dxf))

    assert "V12" in compact["text_labels"]
    assert "P12" in compact["text_labels"]


def test_agent_missions_require_explicit_opening_furniture_and_mep_review():
    from app.api.cad_bim import AGENT_ROLES

    missions = {name: mission for name, _, mission in AGENT_ROLES}

    assert "puertas" in missions["bim_arch_structure"].lower()
    assert "ventanas" in missions["bim_arch_structure"].lower()
    assert "mobiliario" in missions["bim_arch_structure"].lower()
    assert "no inventes" in missions["bim_mep"].lower()
    assert "electricidad" in missions["bim_mep"].lower()
    assert "gas" in missions["bim_mep"].lower()
    assert "hvac" in missions["bim_mep"].lower()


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
