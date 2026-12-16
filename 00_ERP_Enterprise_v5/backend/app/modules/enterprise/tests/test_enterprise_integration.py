from fastapi import HTTPException

from backend.app.modules.enterprise.api import (
    CommitRequest,
    ElectricalRequest,
    GasRequest,
    ModelCandidateRequest,
    SLORequest,
    WallRequest,
    WaterRequest,
)
from backend.app.modules.enterprise import api


class _Auth:
    tenant_id = "00000000-0000-0000-0000-000000000000"
    subject_id = "11111111-1111-1111-1111-111111111111"


def test_wall_authoring_is_parametric_and_draft():
    result = api.create_wall(WallRequest(length=6, height=3, thickness=0.15), _Auth())
    assert result["parameters"]["Area"] == 18
    assert abs(result["parameters"]["Volume"] - 2.7) < 1e-12
    assert result["delivery_state"] == "DRAFT"
    assert len(result["solid"]["verts"]) == 8


def test_model_commit_and_diff_are_tenant_scoped_and_draft():
    first = api.commit(CommitRequest(model={"elements": [{"GlobalId": "A", "type": "wall"}]}, author="A", comment="rev1"), _Auth())
    second = api.commit(CommitRequest(model={"elements": [{"GlobalId": "A", "type": "wall"}, {"GlobalId": "B", "type": "wall"}]}, author="A", comment="rev2"), _Auth())
    result = api.diff(first["rev"], second["rev"], _Auth())
    assert result["added"] == ["B"]
    assert first["persistence_status"] == "IN_MEMORY_ONLY"


def test_mep_preliminary_checks():
    water = api.water(WaterRequest(flow_m3s=0.003, length_m=40, hf_max_m=8), _Auth())
    electrical = api.electrical(ElectricalRequest(current_A=30, length_m=40, conductor_mm2=10), _Auth())
    gas = api.gas(GasRequest(total_btu_h=65000, length_ft=50), _Auth())
    assert water["delivery_state"] == "DRAFT"
    assert electrical["drop_pct"] >= 0
    assert isinstance(electrical["acceptable_nec_3pct"], bool)
    assert gas["pipe_diameter_nominal"]


def test_collision_and_slo_helpers():
    collision = api.clashes([
        {"GlobalId": "A", "verts": [(0, 0, 0), (2, 2, 2)]},
        {"GlobalId": "B", "verts": [(1, 1, 1), (3, 3, 3)]},
    ], _Auth())
    report = api.slo(SLORequest(uptime_s=995, total_s=1000, latencies_ms=[100, 200, 500], errors=2, requests=100), _Auth())
    assert collision["count"] == 1
    assert "SLOAvailabilityBurn" in report["alerts"]


def test_ai_registry_requires_governance_gate():
    candidate = api.register_model_candidate(
        ModelCandidateRequest(name="structural-assistant", version="1.0", metrics={"accuracy": 0.95}),
        _Auth(),
    )
    assert candidate["stage"] == "candidate"
    promoted = api.promote_model(
        __import__("backend.app.modules.enterprise.api", fromlist=["ModelActionRequest"]).ModelActionRequest(
            name="structural-assistant", version="1.0"
        ),
        _Auth(),
    )
    assert promoted["stage"] == "production"


def test_ai_registry_rejects_low_accuracy():
    try:
        api.register_model_candidate(
            ModelCandidateRequest(name="bad-model", version="1.0", metrics={"accuracy": 0.50}),
            _Auth(),
        )
        assert False
    except HTTPException as exc:
        assert exc.status_code == 422
