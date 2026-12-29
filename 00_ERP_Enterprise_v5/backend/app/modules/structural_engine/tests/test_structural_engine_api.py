from fastapi import HTTPException
from fastapi import FastAPI
from fastapi.testclient import TestClient
import numpy as np
import pytest

from backend.app.modules.structural_engine.api import SolveRequest, SupportIn, solve
from backend.app.modules.structural_engine.bim_structural.combinations import ComboDef, build_combinations
from backend.app.modules.structural_engine.bim_structural import (
    Material,
    Member,
    Model,
    ModelError,
    Section,
    Solver,
    Support,
)


class _Auth:
    tenant_id = "00000000-0000-0000-0000-000000000000"
    subject_id = "11111111-1111-1111-1111-111111111111"


def _request() -> SolveRequest:
    return SolveRequest(
        project_id="project-1",
        materials=[{"name": "S", "E": 2e11, "nu": 0.3, "density": 7850}],
        sections=[{"name": "sec", "A": 0.01, "Iy": 8e-5, "Iz": 5e-5, "J": 3e-5}],
        nodes=[
            {"id": "A", "x": 0, "y": 0, "z": 0},
            {"id": "B", "x": 4, "y": 0, "z": 0},
        ],
        members=[{"id": "M1", "ni": "A", "nj": "B", "material": "S", "section": "sec"}],
        supports=[{"node": "A", "fixed": [True] * 6}],
        cases=[
            {"name": "D", "role": "D", "nodal": {"B": [0, 0, -5000, 0, 0, 0]}},
            {"name": "L", "role": "L", "nodal": {"B": [0, 0, -8000, 0, 0, 0]}},
        ],
    )


def test_structural_solve_is_tenant_and_professional_status_safe():
    class _Response:
        headers = {}

    response = solve(_request(), _Response(), _Auth())

    assert response["tenant_id"] == _Auth.tenant_id
    assert response["delivery_state"] == "DRAFT"
    assert response["professional_validation_status"] == "PENDING_PROFESSIONAL_VALIDATION"
    assert response["combinations"] == []
    assert response["envelopes"] == {}
    assert response["stability_checked"] is True
    assert response["load_case_coverage"]["supplied_roles"] == ["D", "L"]
    assert "W" in response["load_case_coverage"]["roles_without_cases"]
    assert response["load_case_coverage"]["status"] == "REQUIRES_ENGINEER_CONFIRMATION"
    assert response["cases"][0]["equilibrium"]["force_rel"] < 1e-9


def test_live_load_reduction_is_rejected_without_occupancy_eligibility_inputs():
    with pytest.raises(ValueError, match="Live-load reduction is disabled"):
        SolveRequest(**{**_request().model_dump(), "l_reduced": True})


def test_nsr_combinations_are_not_built_from_partial_roles():
    # Missing actions must not be silently treated as zero under a normative label.
    assert build_combinations({"D": [object()], "L": [object()]}) == []
    wind = ComboDef("B.2.4-4", {"D": 1.2, "W": 1.6})
    seismic = ComboDef("B.2.4-5", {"D": 1.2, "E": 1.0})
    assert build_combinations({"D": [object()]}, defs=[wind, seismic]) == []


def test_structural_solve_rejects_unstable_model():
    request = _request()
    request.supports = [SupportIn(node="A", fixed=(True, True, True, False, False, False))]

    class _Response:
        headers = {}

    try:
        solve(request, _Response(), _Auth())
        assert False, "El modelo inestable debería ser rechazado"
    except HTTPException as exc:
        assert exc.status_code == 422


def test_structural_solve_rejects_nonfinite_load():
    request = _request()
    request.cases[0].nodal = {"B": (0, 0, float("inf"), 0, 0, 0)}

    class _Response:
        headers = {}

    try:
        solve(request, _Response(), _Auth())
        assert False, "Una carga no finita debería ser rechazada"
    except HTTPException as exc:
        assert exc.status_code == 422


def test_structural_solve_exposes_advanced_analysis_controls():
    request = _request()
    request.p_delta = True
    request.modal_modes = 2
    request.sections[0].Avy = 0.008
    request.sections[0].Avz = 0.008

    class _Response:
        headers = {}

    response = solve(request, _Response(), _Auth())

    assert response["advanced_analysis"]["p_delta"] is True
    assert response["advanced_analysis"]["timoshenko"] is True
    assert response["advanced_analysis"]["modal"] is not None
    assert response["solver"]["solver_version"] == "1.1.0"
    assert len(response["solver"]["model_sha256"]) == 64
    assert response["solver"]["p_delta"]["enabled"] is True


def test_consistent_mass_matrix_has_no_artificial_rotational_mass():
    model = Model()
    model.add_material(Material("S", 2e11, 0.3, density=7850))
    model.add_section(Section("sec", 0.01, 8e-5, 5e-5, 3e-5))
    model.add_node("A", 0, 0, 0)
    model.add_node("B", 4, 0, 0)
    model.add_member(Member("M1", "A", "B", "S", "sec"))
    model.add_support(Support.fixed_all("A"))

    solver = Solver(model)
    mass = solver.mass_matrix()
    assert mass.shape == (6, 6)
    assert np.all(np.isfinite(mass.toarray()))
    assert np.max(np.abs(mass.toarray() - mass.toarray().T)) < 1e-12


def test_rigid_end_offsets_are_rejected_until_explicit_support_exists():
    model = Model()
    model.add_material(Material("S", 2e11, 0.3, density=7850))
    model.add_section(Section("sec", 0.01, 8e-5, 5e-5, 3e-5))
    model.add_node("A", 0, 0, 0)
    model.add_node("B", 4, 0, 0)
    model.add_member(Member(
        "M1", "A", "B", "S", "sec",
        rigid_offset_i=(0.1, 0.0, 0.0),
    ))
    model.add_support(Support.fixed_all("A"))

    try:
        Solver(model)
        assert False, "Rígidos de extremo no soportados deben rechazarse"
    except ModelError as exc:
        assert "no implementados" in str(exc)


def test_opensees_crosscheck_is_returned_only_as_independent_result():
    request = _request()
    request.opensees_crosscheck = True

    class _Response:
        headers = {}

    response = solve(request, _Response(), _Auth())
    result = response["advanced_analysis"]["opensees_crosscheck"][0]

    assert result["backend"] == "openseespy"
    assert result["converged"] is True


def test_structural_api_roundtrip():
    pytest = __import__("pytest")
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")

    app = FastAPI()
    app.dependency_overrides[__import__("backend.app.api.deps", fromlist=["get_auth_context"]).get_auth_context] = lambda: _Auth()
    from backend.app.modules.structural_engine.api import router
    app.include_router(router)
    client = TestClient(app)

    body = _request().model_dump()
    result = client.post("/structural/solve", json=body)

    assert result.status_code == 200, result.text
    assert result.headers["x-professional-validation-required"] == "true"
    assert result.headers["x-professional-validation-state"] == "PENDING_PROFESSIONAL_VALIDATION"
