import asyncio
import hashlib

import ezdxf
import pytest
from fastapi import HTTPException

from backend.app.modules.digital_twin.api.bim_router import (
    DesignDraftRequest,
    ProfessionalValidationRecord,
    generate_design_draft,
    record_professional_validation,
)


class _Auth:
    tenant_id = "00000000-0000-0000-0000-000000000000"
    subject_id = "11111111-1111-1111-1111-111111111111"


def test_generated_draft_requires_professional_validation(tmp_path):
    response = asyncio.run(generate_design_draft(
        DesignDraftRequest(
            project_type="fabrica",
            mode="hybrid",
            floors=2,
            floor_elevations_m=[0.0, 4.15],
            width_m=40,
            depth_m=30,
            bedrooms=0,
            bathrooms=4,
            quantity=2,
        ),
        _Auth(),
    ))

    path = tmp_path / "fabrica.dxf"
    path.write_bytes(response.body)
    drawing = ezdxf.readfile(path)
    layers = {layer.dxf.name for layer in drawing.layers}

    assert len(drawing.modelspace()) > 0
    assert sum(entity.dxftype() == "CIRCLE" for entity in drawing.modelspace()) > 0
    assert any(entity.dxf.layer == "EJES" for entity in drawing.modelspace())
    assert "NIVEL-01-ARQ-MUROS" in layers
    assert "NIVEL-02-ARQ-MUROS" in layers
    assert "NIVEL-02-EST-COLUMNAS" in layers
    elevation_markers = {
        entity.dxf.text
        for entity in drawing.modelspace().query("TEXT")
        if entity.dxf.layer == "TEXTOS" and "BIM_LEVEL_ELEVATION:" in entity.dxf.text
    }
    assert any("BIM_LEVEL_ELEVATION:01=0.0000" in marker for marker in elevation_markers)
    assert any("BIM_LEVEL_ELEVATION:02=4.1500" in marker for marker in elevation_markers)
    assert b"APROBACION PROFESIONAL OBLIGATORIA" in response.body
    assert response.headers["x-professional-validation-required"] == "true"
    assert response.headers["x-professional-validation-state"] == "PENDING_PROFESSIONAL_VALIDATION"
    assert response.headers["x-delivery-state"] == "DRAFT"


@pytest.mark.parametrize(
    ("floor_elevations_m", "detail"),
    [
        ([0.0], "Debe declararse una elevación para cada piso."),
        ([0.0, 0.0], "Las elevaciones deben aumentar estrictamente desde el nivel 1."),
        ([0.0, float("nan")], "Las elevaciones deben ser valores numéricos finitos."),
    ],
)
def test_generated_draft_rejects_missing_or_invalid_floor_elevations(floor_elevations_m, detail):
    with pytest.raises(HTTPException) as error:
        asyncio.run(generate_design_draft(
            DesignDraftRequest(
                project_type="edificio",
                mode="modular",
                floors=2,
                floor_elevations_m=floor_elevations_m,
                width_m=12,
                depth_m=10,
                bedrooms=0,
                bathrooms=1,
            ),
            _Auth(),
        ))

    assert error.value.status_code == 422
    assert error.value.detail == detail


def test_validation_manifest_requires_conditions_and_records_explicit_status():
    record = ProfessionalValidationRecord(
        project_id="project-1",
        deliverable_id="deliverable-1",
        deliverable_version="v1",
        content_sha256=hashlib.sha256(b"deliverable").hexdigest(),
        professional_name="Profesional Responsable",
        professional_id="REG-123",
        discipline="Ingenieria estructural",
        jurisdiction="Neiva, Colombia",
        scope="Modelado estructural",
        criteria="Normativa aplicable vigente",
        conditions="Adjuntar memoria de calculo",
        status="VALIDATED_WITH_CONDITIONS",
        review_date="2026-12-15",
        signature_reference="firma-verificable-1",
    )

    response = asyncio.run(record_professional_validation(record, _Auth()))

    assert response["validation_status_submitted"] == "VALIDATED_WITH_CONDITIONS"
    assert response["persistence_status"] == "NOT_PERSISTED"
    assert response["deliverable_status"] == "PENDING_PROFESSIONAL_VALIDATION"
    assert response["tenant_id"] == _Auth.tenant_id


class _SessionRecorder:
    def __init__(self):
        self.params = None
        self.committed = False

    async def execute(self, statement, params):
        self.params = params
        return None

    async def commit(self):
        self.committed = True


def test_validation_manifest_persists_when_tenant_session_is_available():
    record = ProfessionalValidationRecord(
        project_id="project-1",
        deliverable_id="deliverable-1",
        deliverable_version="v1",
        content_sha256=hashlib.sha256(b"deliverable").hexdigest(),
        professional_name="Profesional Responsable",
        professional_id="REG-123",
        discipline="Ingenieria estructural",
        jurisdiction="Neiva, Colombia",
        scope="Modelado estructural",
        criteria="Normativa aplicable vigente",
        conditions=None,
        status="VALIDATED",
        review_date="2026-12-15",
        valid_until="2027-12-15",
        signature_reference="firma-verificable-1",
    )
    session = _SessionRecorder()

    response = asyncio.run(record_professional_validation(record, _Auth(), session))

    assert response["persistence_status"] == "PERSISTED"
    assert response["validation_record_id"]
    assert session.params["tenant_id"] == _Auth.tenant_id
    assert session.params["recorded_by"] == _Auth.subject_id
    assert session.committed is True
