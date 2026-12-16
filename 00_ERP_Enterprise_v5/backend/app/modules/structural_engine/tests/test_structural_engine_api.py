from fastapi import HTTPException
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.modules.structural_engine.api import SolveRequest, SupportIn, solve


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
    assert "M1" in response["envelopes"]
    assert response["stability_checked"] is True
    assert response["cases"][0]["equilibrium"]["force_rel"] < 1e-9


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
