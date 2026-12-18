import base64
import io
import json
import zipfile
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from backend.app.modules.digital_twin.api import dxf_to_ifc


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


def test_safe_stem_removes_paths_and_unsafe_characters():
    assert dxf_to_ifc._safe_stem(r"..\plans\Torre central!.dxf") == "Torre_central"


def test_model_version_is_scoped_to_converter_revision():
    source_sha256 = "a" * 64

    assert dxf_to_ifc._model_version(source_sha256, True) == (
        "dxf-aaaaaaaaaaaa-bimpro-2.6.10-rnone-uh-sm"
    )
    assert dxf_to_ifc._model_version(source_sha256, True, "m") == (
        "dxf-aaaaaaaaaaaa-bimpro-2.6.10-rnone-um-sm"
    )
    assert dxf_to_ifc._model_version(
        source_sha256, True, "header", "residential-slabs-015"
    ) == "dxf-aaaaaaaaaaaa-bimpro-2.6.10-rrs015-uh-sm"
    assert dxf_to_ifc._model_version(
        source_sha256, True, "m", "residential-slabs-015-pitched", "manual"
    ) == "dxf-aaaaaaaaaaaa-bimpro-2.6.10-rrs015p-um-sm"
    assert dxf_to_ifc._model_version(
        source_sha256, True, "m", "none", "automatic"
    ) == "dxf-aaaaaaaaaaaa-bimpro-2.6.10-rnone-um-sa"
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
    assert "BIMPro-2.6.10" in current_engine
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
