import base64
import hashlib
import io
import json
import time
import zipfile
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.modules.digital_twin.api import cad_agent, dxf_to_ifc


class FakeResponse:
    status = 200
    headers = {
        "X-Conversion-Report": base64.b64encode(
            json.dumps({"status": "DRAFT", "quality": "REVIEW_REQUIRED"}).encode()
        ).decode()
    }

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit):
        return b"ISO-10303-21;DATA;ENDSEC;END-ISO-10303-21;"


def test_post_to_converter_returns_ifc_and_report():
    with patch.object(dxf_to_ifc, "urlopen", return_value=FakeResponse()):
        output, report = dxf_to_ifc._post_to_converter(
            "http://cad-converter:8080/convert-ifc",
            "worker-secret",
            b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n",
        )

    assert output.startswith(b"ISO-10303-21;")
    assert report == {"status": "DRAFT", "quality": "REVIEW_REQUIRED"}


@pytest.mark.asyncio
async def test_ifc_entities_are_inserted_in_bounded_json_batches(monkeypatch):
    monkeypatch.setattr(dxf_to_ifc, "IFC_ENTITY_BATCH_MAX_BYTES", 250)
    monkeypatch.setattr(dxf_to_ifc, "IFC_ENTITY_BATCH_MAX_ROWS", 2)
    payload_sizes = [1, 1, 100, 100, 1, 1]
    entity_rows = [
        {"express_id": index, "payload": "x" * size}
        for index, size in enumerate(payload_sizes)
    ]
    calls = []

    class FakeSession:
        async def execute(self, statement, params):
            calls.append((str(statement), params))

    await dxf_to_ifc._insert_ifc_entities_in_batches(
        FakeSession(), uuid4(), uuid4(), entity_rows,
    )

    assert len(calls) > 1
    assert all("INSERT INTO twin_ifc_entities" in statement for statement, _ in calls)
    assert all(
        len(params["rows"].encode("utf-8")) <= 250
        for _, params in calls
    )
    assert all(len(json.loads(params["rows"])) <= 2 for _, params in calls)
    assert [
        row
        for _, params in calls
        for row in json.loads(params["rows"])
    ] == entity_rows


def test_express_to_node_mapping_is_linear_and_exact():
    total = 50_000
    entity_node_ids = {i: uuid4() for i in range(total)}
    entity_by_express = {i: {"global_id": f"g{i}"} for i in range(total)}
    node_ids = {i: uuid4() for i in range(total - 1)}
    rows = [{"code": f"IFC:g{i}", "id": node_id} for i, node_id in node_ids.items()]

    started = time.perf_counter()
    mapping = dxf_to_ifc._map_express_to_node(entity_node_ids, entity_by_express, rows)

    assert time.perf_counter() - started < 5
    assert mapping == node_ids


def test_safe_stem_removes_paths_and_unsafe_characters():
    assert dxf_to_ifc._safe_stem(r"..\plans\Torre central!.dxf") == "Torre_central"


def test_plan_pdf_bundle_requires_only_source_dxf_and_reference_pdf():
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("source.dxf", b"DXF bytes")
        bundle.writestr("reference.pdf", b"%PDF-1.7\n")

    assert dxf_to_ifc._unpack_plan_bundle(archive.getvalue()) == (
        b"DXF bytes",
        b"%PDF-1.7\n",
    )


def test_plan_pdf_hash_changes_conversion_identity():
    source_sha256 = "a" * 64
    first_pdf_sha256 = "b" * 64
    second_pdf_sha256 = "c" * 64

    first_engine = dxf_to_ifc._converter_engine(
        True, "m", "none", "manual", first_pdf_sha256,
    )
    second_engine = dxf_to_ifc._converter_engine(
        True, "m", "none", "manual", second_pdf_sha256,
    )
    first_version = dxf_to_ifc._model_version(
        source_sha256, True, "m", "none", "manual", first_pdf_sha256,
    )
    second_version = dxf_to_ifc._model_version(
        source_sha256, True, "m", "none", "manual", second_pdf_sha256,
    )

    assert first_engine != second_engine
    assert first_version != second_version
    assert len(first_version) <= 80


def test_download_latest_bim_pro_viewer_for_model_is_tenant_scoped():
    tenant_id = str(uuid4())
    subject_id = str(uuid4())
    model_version_id = uuid4()
    query_text = []

    class FakeResult:
        def mappings(self):
            return self

        def first(self):
            return {
                "viewer_html": b"<!doctype html><title>Casa Ianua</title>",
                "output_filename": "Casa_Ianua_3D.ifc",
            }

    class FakeSession:
        async def execute(self, statement, params):
            query_text.append(str(statement))
            assert params == {
                "tenant": UUID(tenant_id),
                "model_version_id": model_version_id,
            }
            return FakeResult()

    async def override_session():
        yield FakeSession()

    test_app = FastAPI()
    test_app.include_router(dxf_to_ifc.router, prefix="/api/v1")
    test_app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        tenant_id, subject_id,
    )
    test_app.dependency_overrides[get_tenant_session] = override_session

    response = TestClient(test_app).get(
        f"/api/v1/digital-twin/bim/models/{model_version_id}/viewer",
    )

    assert response.status_code == 200
    assert response.content == b"<!doctype html><title>Casa Ianua</title>"
    assert response.headers["Content-Type"].startswith("text/html")
    assert response.headers["Content-Disposition"] == (
        'attachment; filename="Casa_Ianua_3D-viewer.html"'
    )
    assert "c.tenant_id=:tenant" in query_text[0]
    assert "ORDER BY c.created_at DESC, c.id DESC" in query_text[0]


def test_download_latest_bim_pro_viewer_returns_not_found_when_model_has_no_viewer():
    class FakeResult:
        def mappings(self):
            return self

        def first(self):
            return None

    class FakeSession:
        async def execute(self, _statement, _params):
            return FakeResult()

    async def override_session():
        yield FakeSession()

    test_app = FastAPI()
    test_app.include_router(dxf_to_ifc.router, prefix="/api/v1")
    test_app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        str(uuid4()), str(uuid4()),
    )
    test_app.dependency_overrides[get_tenant_session] = override_session

    response = TestClient(test_app).get(
        f"/api/v1/digital-twin/bim/models/{uuid4()}/viewer",
    )

    assert response.status_code == 404
    assert "no tiene un visor BIM Pro guardado" in response.json()["detail"]


def test_model_version_is_scoped_to_converter_revision():
    source_sha256 = "a" * 64

    assert dxf_to_ifc._model_version(source_sha256, True) == (
        "dxf-aaaaaaaaaaaa-bimpro-2.7.9-rnone-uh-sm"
    )
    assert dxf_to_ifc._model_version(source_sha256, True, "m") == (
        "dxf-aaaaaaaaaaaa-bimpro-2.7.9-rnone-um-sm"
    )
    assert dxf_to_ifc._model_version(
        source_sha256, True, "header", "residential-slabs-015"
    ) == "dxf-aaaaaaaaaaaa-bimpro-2.7.9-rrs015-uh-sm"
    assert dxf_to_ifc._model_version(
        source_sha256, True, "m", "residential-slabs-015-pitched", "manual"
    ) == "dxf-aaaaaaaaaaaa-bimpro-2.7.9-rrs015p-um-sm"
    assert dxf_to_ifc._model_version(
        source_sha256, True, "m", "none", "automatic"
    ) == "dxf-aaaaaaaaaaaa-bimpro-2.7.9-rnone-um-sa"
    assert len(
        dxf_to_ifc._model_version(
            source_sha256, True, "m", "residential-slabs-015-pitched", "manual"
        )
    ) <= 80
    assert dxf_to_ifc._model_version(source_sha256, False) == "dxf-aaaaaaaaaaaa-standard"
    assert "residential-slabs-015-pitched" in dxf_to_ifc.ROOF_CONFIGURATIONS


def test_converter_engine_revision_invalidates_previous_bim_pro_cache(monkeypatch):
    current_engine = dxf_to_ifc._converter_engine(
        True, "header", "none", "manual",
    )
    monkeypatch.setattr(dxf_to_ifc, "BIM_PRO_VERSION", "2.6.9")

    previous_engine = dxf_to_ifc._converter_engine(
        True, "header", "none", "manual",
    )

    assert current_engine != previous_engine
    assert "BIMPro-2.7.9" in current_engine
    assert "BIMPro-2.6.9" in previous_engine


def test_cad_agent_analysis_requires_matching_source_and_complete_unique_reports():
    source_sha256 = "a" * 64
    analysis = {
        "status": "analysis-only",
        "source": {"sha256": source_sha256},
        "agents": [{
            "agent": "cad_drawing_analyst",
            "status": "analysis-only",
            "report": "Evidencia revisada.",
            "requires_human_review": True,
            "professional_validation_required": True,
        }],
        "ifc_generated": False,
    }

    assert dxf_to_ifc._validate_cad_agent_analysis(analysis, source_sha256) is analysis
    with pytest.raises(HTTPException) as mismatch:
        dxf_to_ifc._validate_cad_agent_analysis(analysis, "b" * 64)
    assert mismatch.value.status_code == 409

    incomplete = {**analysis, "agents": []}
    with pytest.raises(HTTPException) as missing:
        dxf_to_ifc._validate_cad_agent_analysis(incomplete, source_sha256)
    assert missing.value.status_code == 422


def test_attach_cad_agent_analysis_accepts_signed_envelope_and_rejects_tampering(monkeypatch):
    tenant_id = str(uuid4())
    subject_id = str(uuid4())
    conversion_id = uuid4()
    source_sha256 = hashlib.sha256(b"plan.dxf").hexdigest()
    analysis = {
        "request_id": str(uuid4()),
        "status": "analysis-only",
        "source": {
            "filename": "plan.dxf",
            "sha256": source_sha256,
            "extent_xy": [0.0, 1.0, 12.5, 2.0],
        },
        "agents": [{
            "agent": "cad_drawing_analyst",
            "status": "analysis-only",
            "report": "Evidencia revisada.",
            "requires_human_review": True,
            "professional_validation_required": True,
        }],
        "warnings": [],
        "ifc_generated": False,
    }
    token = "internal-token"
    browser_analysis = cad_agent.create_agent_analysis_envelope(
        analysis, token, tenant_id,
    )

    class FakeResult:
        def mappings(self):
            return self

        def first(self):
            return {
                "source_sha256": source_sha256,
                "model_version_id": None,
                "report": {"status": "DRAFT"},
            }

    class FakeSession:
        async def execute(self, statement, _params):
            if "SELECT source_sha256" in str(statement):
                return FakeResult()
            return None

        async def commit(self):
            return None

    session = FakeSession()

    async def override_session():
        yield session

    test_app = FastAPI()
    test_app.include_router(dxf_to_ifc.router, prefix="/api/v1")
    test_app.dependency_overrides[get_auth_context] = lambda: AuthContext(
        tenant_id, subject_id,
    )
    test_app.dependency_overrides[get_tenant_session] = override_session
    monkeypatch.setenv("CAD_AGENT_TOKEN", token)

    client = TestClient(test_app)
    endpoint = f"/api/v1/digital-twin/bim/conversions/{conversion_id}/cad-analysis"
    tampered_analysis = {
        **browser_analysis,
        "integrity_payload": browser_analysis["integrity_payload"][:-4] + "AAAA",
    }
    tampered_response = client.put(endpoint, json=tampered_analysis)
    assert tampered_response.status_code == 403

    response = client.put(
        endpoint,
        json=browser_analysis,
    )

    assert response.status_code == 200
    assert response.json()["conversion_id"] == str(conversion_id)
    assert response.json()["report"]["cad_agent_analysis"]["source"]["extent_xy"] == [
        0, 1, 12.5, 2,
    ]

    legacy_analysis = {
        **analysis,
        "source": {
            **analysis["source"],
            "extent_xy": [0, 1, 12.5, 2],
        },
        "integrity_signature": cad_agent.sign_agent_analysis(
            analysis, token, tenant_id,
        ),
    }
    legacy_response = client.put(endpoint, json=legacy_analysis)
    assert legacy_response.status_code == 200

def test_post_to_converter_pro_returns_ifc_viewer_and_report():
    report = {
        "status": "DRAFT",
        "quality": "REVIEW_REQUIRED",
        "details": "x" * 70_000,
    }
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("model.ifc", b"ISO-10303-21;DATA;ENDSEC;END-ISO-10303-21;")
        bundle.writestr("viewer.html", b"<!doctype html><title>BIM Pro</title>")
        bundle.writestr("report.json", json.dumps(report))
    response = FakeResponse()
    response.headers = {}
    response.read = lambda _limit: archive.getvalue()

    with patch.object(dxf_to_ifc, "urlopen", return_value=response) as urlopen_mock:
        output, viewer, report = dxf_to_ifc._post_to_converter_pro(
            "http://cad-converter:8080/convert-ifc-pro",
            "worker-secret",
            b"0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n",
            unit_override="m",
            roof_configuration="residential-slabs-015",
            unit_selection_mode="automatic",
        )

    assert output.startswith(b"ISO-10303-21;")
    assert b"BIM Pro" in viewer
    assert report["quality"] == "REVIEW_REQUIRED"
    assert len(report["details"]) == 70_000
    assert urlopen_mock.call_args.args[0].get_header("X-unit-override") == "m"
    assert urlopen_mock.call_args.args[0].get_header("X-roof-configuration") == "residential-slabs-015"
    assert urlopen_mock.call_args.args[0].get_header("X-unit-selection-mode") == "automatic"


def test_post_to_converter_pro_bundles_reference_pdf():
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("model.ifc", b"ISO-10303-21;DATA;ENDSEC;END-ISO-10303-21;")
        bundle.writestr("viewer.html", b"<!doctype html><title>BIM Pro</title>")
        bundle.writestr("report.json", json.dumps({"quality": "REVIEW_REQUIRED"}))
    response = FakeResponse()
    response.headers = {}
    response.read = lambda _limit: archive.getvalue()

    with patch.object(dxf_to_ifc, "urlopen", return_value=response) as urlopen_mock:
        dxf_to_ifc._post_to_converter_pro(
            "http://cad-converter:8080/convert-ifc-pro",
            "worker-secret",
            b"DXF bytes",
            reference_pdf=b"%PDF-1.7\n",
        )

    request = urlopen_mock.call_args.args[0]
    assert request.full_url.endswith("/convert-ifc-pro-with-plan")
    assert request.get_header("Content-type") == "application/zip"
    with zipfile.ZipFile(io.BytesIO(request.data)) as bundle:
        assert set(bundle.namelist()) == {"source.dxf", "reference.pdf"}
        assert bundle.read("source.dxf") == b"DXF bytes"
        assert bundle.read("reference.pdf") == b"%PDF-1.7\n"
