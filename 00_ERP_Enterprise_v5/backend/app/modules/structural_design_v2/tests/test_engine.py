from __future__ import annotations

import json
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from uuid import UUID

import ezdxf
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.modules.structural_design_v2.api import (
    _canonical_json,
    _get_row,
    _report_payload,
    router,
)
from backend.app.modules.structural_design_v2.engine.orchestrator import (
    build_report,
    generate_design,
)
from backend.app.modules.structural_design_v2.engine.dxf_export import _grid_axis_label
from backend.app.modules.structural_design_v2.schemas import (
    CreateProposalRequest,
    DesignRequest,
    GridSpec,
    grid_element_id,
    parse_grid_element_id,
)


def test_generated_dxf_is_r2018_watermarked_draft():
    request = DesignRequest(
        project_id=UUID("11111111-1111-1111-1111-111111111111")
    )

    record, dxf, memo = generate_design(request)

    assert record.status.value == "DRAFT"
    assert b"AC1032" in dxf
    assert b"NO CONSTRUIR" in dxf
    drawing = ezdxf.read(StringIO(dxf.decode("utf-8")))
    assert len(drawing.modelspace()) > 0
    assert b"NOT_CALCULATED" in memo
    footing = record.report.footings[0]
    assert (footing.width_m, footing.depth_m, footing.reinforcement) == (
        3.5,
        0.75,
        "#5 @ 0.125 m en ambas direcciones, inferior",
    )
    assert any("Sismo y viento NO calculados" in warning for warning in record.report.warnings)
    assert record.report.all_checks_pass is True


def test_preliminary_report_does_not_claim_missing_analysis():
    request = DesignRequest(
        project_id=UUID("22222222-2222-2222-2222-222222222222")
    )

    report = build_report(request)

    assert any("flexocompresión" in warning for warning in report.warnings)
    assert any("asentamientos" in warning for warning in report.warnings)
    assert all(not footing.bearing_ok or footing.depth_m > 0 for footing in report.footings)


def test_design_request_rejects_nonfinite_dimensions_and_unknown_fields():
    with pytest.raises(ValueError):
        DesignRequest.model_validate(
            {
                "project_id": "33333333-3333-3333-3333-333333333333",
                "beams": [
                    {
                        "id": "B1",
                        "span_m": float("nan"),
                        "tributary_width_m": 5,
                    }
                ],
            }
        )

    with pytest.raises(ValueError):
        DesignRequest.model_validate(
            {
                "project_id": "33333333-3333-3333-3333-333333333333",
                "unrecognized_input": True,
            }
        )


def test_multidigit_grid_ids_are_unique_and_parseable():
    ids = {grid_element_id(ix, iy) for ix in range(30) for iy in range(30)}

    assert len(ids) == 900
    assert grid_element_id(10, 0) == "C10-0"
    assert grid_element_id(1, 10) == "C1-10"
    assert parse_grid_element_id("C10") == (1, 0)
    assert parse_grid_element_id("C10-0") == (10, 0)
    assert all(
        parse_grid_element_id(grid_element_id(ix, iy)) == (ix, iy)
        for ix in range(30)
        for iy in range(30)
    )
    request = DesignRequest(
        project_id=UUID("abababab-abab-abab-abab-abababababab"),
        grid=GridSpec(nx=12, ny=12),
    )
    assert len({column.id for column in request.columns}) == 144
    _, dxf, _ = generate_design(request)
    drawing = ezdxf.read(StringIO(dxf.decode("utf-8")))
    footing_centers_x = {
        round((min(point[0] for point in entity.get_points("xy")) +
               max(point[0] for point in entity.get_points("xy"))) / 2, 3)
        for entity in drawing.modelspace().query('LWPOLYLINE[layer=="STR-FOOT"]')
    }
    assert 60.0 in footing_centers_x


def test_design_profile_cannot_be_mislabeled_as_nsr10():
    with pytest.raises(ValueError):
        DesignRequest(
            project_id=UUID("33333333-3333-3333-3333-333333333333"),
            code="NSR-10",
        )


def test_report_payload_marks_colombian_normative_compliance_unestablished():
    request = DesignRequest(project_id=UUID("44444444-4444-4444-4444-444444444444"))
    payload = _report_payload(build_report(request))
    assert payload["normative_status"] == "NOT_ESTABLISHED"
    assert payload["nsr10_compliant"] is False


def test_dxf_grid_axis_labels_extend_beyond_z():
    assert [_grid_axis_label(index) for index in (0, 25, 26, 29)] == [
        "A",
        "Z",
        "AA",
        "AD",
    ]


def test_canonical_json_ignores_mapping_order():
    assert _canonical_json({"b": 2, "a": 1}) == _canonical_json({"a": 1, "b": 2})


def test_api_labels_passed_checks_as_preliminary_only():
    request = DesignRequest(
        project_id=UUID("77777777-7777-7777-7777-777777777777")
    )
    payload = _report_payload(build_report(request))

    assert "all_checks_pass" not in payload
    assert payload["implemented_preliminary_checks_pass"] is True
    assert payload["construction_authorized"] is False


@pytest.mark.asyncio
async def test_design_lookup_is_tenant_scoped_and_hides_missing_records():
    tenant_id = UUID("44444444-4444-4444-4444-444444444444")
    design_id = UUID("55555555-5555-5555-5555-555555555555")
    auth = AuthContext(str(tenant_id), "66666666-6666-6666-6666-666666666666")

    class Result:
        def mappings(self):
            return self

        def first(self):
            return None

    class Session:
        params = None

        async def execute(self, statement, params):
            self.params = params
            return Result()

    session = Session()

    with pytest.raises(HTTPException) as raised:
        await _get_row(design_id, auth, session)

    assert raised.value.status_code == 404
    assert session.params == {"design_id": design_id, "tenant_id": tenant_id}


def test_structural_proposal_requires_complete_requirements():
    CreateProposalRequest(
        project_id=UUID("cccccccc-cccc-cccc-cccc-cccccccccccc"),
        title="Anteproyecto estructura",
        requirements={
            "project_name": "Casa modelo",
            "description": "Vivienda con dos plantas",
            "building_use": "Residencial",
            "floors": 2,
            "floor_elevations_m": [0.0, 3.2],
            "required_formats": ["DXF", "IFC4", "PDF"],
            "accepted_layers": {"STR": "IfcBuildingElementProxy"},
            "required_tables": ["Cortes", "Memoria", "Cuantias"],
            "special_considerations": ["Sismo", "Suelo"],
        },
    )
    with pytest.raises(ValueError):
        CreateProposalRequest(
            project_id=UUID("dddddddd-dddd-dddd-dddd-dddddddddddd"),
            title="Requisitos incompletos",
            requirements={
                "project_name": "Casa",
                "description": "Descripcion",
                "building_use": "Residencial",
                "floors": 2,
                "floor_elevations_m": [3.2],
            },
        )


def test_router_registered_and_migration_enforces_tenant_rls():
    router_paths = {route.path for route in router.routes}
    assert "/structural-design-v2/designs" in router_paths
    assert "/structural-design-v2/proposals" in router_paths
    assert "/structural-design-v2/designs/{design_id}/dxf" in router_paths
    main_source = (
        Path(__file__).resolve().parents[3] / "main.py"
    ).read_text(encoding="utf-8")
    assert "structural_design_v2_router" in main_source

    migration = (
        Path(__file__).resolve().parents[5]
        / "migrations"
        / "sql"
        / "20261215_016_structural_design_v2.sql"
    ).read_text(encoding="utf-8")
    assert "ENABLE ROW LEVEL SECURITY" in migration
    assert "FORCE ROW LEVEL SECURITY" in migration
    assert "app.current_tenant_id" in migration


def test_api_creates_downloads_and_verifies_tenant_scoped_draft():
    tenant_id = UUID("88888888-8888-8888-8888-888888888888")
    subject_id = UUID("99999999-9999-9999-9999-999999999999")
    auth = AuthContext(str(tenant_id), str(subject_id))

    class Result:
        def __init__(self, value=None):
            self.value = value

        def mappings(self):
            return self

        def first(self):
            return self.value

        def all(self):
            return [self.value] if self.value else []

    class Session:
        row = None

        async def execute(self, statement, params):
            query = str(statement)
            if "INSERT INTO structural_design_v2_records" in query:
                self.row = {
                    "id": params["id"],
                    "tenant_id": params["tenant_id"],
                    "project_id": params["project_id"],
                    "revision": params["revision"],
                    "status": "DRAFT",
                    "request_json": json.loads(params["request_json"]),
                    "report_json": json.loads(params["report_json"]),
                    "dxf_data": params["dxf_data"],
                    "memo_data": params["memo_data"],
                    "artifact_sha256": params["artifact_sha256"],
                    "created_at": datetime.now(timezone.utc),
                }
                return Result()
            if self.row and self.row["tenant_id"] == params["tenant_id"]:
                return Result(self.row)
            return Result()

    session = Session()
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_auth_context] = lambda: auth

    async def session_override():
        yield session

    app.dependency_overrides[get_tenant_session] = session_override
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/structural-design-v2/designs",
            json={"project_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"},
        )
        assert created.status_code == 201
        body = created.json()
        design_id = body["design_id"]
        assert body["status"] == "DRAFT"
        assert body["construction_authorized"] is False
        assert body["report"]["implemented_preliminary_checks_pass"] is True
        assert body["professional_validation"]["content_sha256"] == body["artifact_sha256"]
        assert client.get(body["artifacts"]["verify"]).json()["integrity_ok"] is True

        downloaded = client.get(body["artifacts"]["dxf"])
        assert downloaded.status_code == 200
        assert b"AC1032" in downloaded.content
        assert downloaded.headers["x-construction-authorized"] == "false"
        assert client.get(body["artifacts"]["memo"]).status_code == 200

        auth = AuthContext(
            "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
            str(subject_id),
        )
        assert client.get(f"/api/v1/structural-design-v2/designs/{design_id}").status_code == 404
