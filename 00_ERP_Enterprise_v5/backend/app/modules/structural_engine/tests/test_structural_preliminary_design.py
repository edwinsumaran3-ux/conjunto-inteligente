import pytest

from backend.app.modules.structural_engine.api import (
    ConcreteBeamRequest,
    FootingRequest,
    SteelTensionRequest,
    preliminary_concrete_beam,
    preliminary_isolated_footing,
    preliminary_steel_tension,
)


class _Auth:
    tenant_id = "00000000-0000-0000-0000-000000000000"
    subject_id = "11111111-1111-1111-1111-111111111111"


def test_preliminary_steel_and_concrete_remain_draft():
    steel = preliminary_steel_tension(
        SteelTensionRequest(fy_MPa=250, fu_MPa=400, Ag_mm2=5000),
        _Auth(),
    )
    concrete = preliminary_concrete_beam(
        ConcreteBeamRequest(b_mm=300, h_mm=500, d_mm=450, As_mm2=1200, fc_MPa=21, fy_MPa=420),
        _Auth(),
    )
    footing = preliminary_isolated_footing(
        FootingRequest(P_kN=500, qa_kPa=150),
        _Auth(),
    )
    assert steel["governing_kN"] > 0
    assert concrete["phiMn_kNm"] > 0
    assert footing["area_m2"] == 500 / 150
    assert steel["delivery_state"] == concrete["delivery_state"] == footing["delivery_state"] == "DRAFT"


def test_preliminary_steel_asd_uses_distinct_resistance_factors():
    lrfd = preliminary_steel_tension(
        SteelTensionRequest(fy_MPa=250, fu_MPa=400, Ag_mm2=5000, LRFD=True),
        _Auth(),
    )
    asd = preliminary_steel_tension(
        SteelTensionRequest(fy_MPa=250, fu_MPa=400, Ag_mm2=5000, LRFD=False),
        _Auth(),
    )
    assert lrfd["tension_yield_kN"] == 1125.0
    assert lrfd["tension_fracture_kN"] == 1500.0
    assert asd["tension_yield_kN"] == pytest.approx(250 * 5000 / 1000 / 1.67)
    assert asd["tension_fracture_kN"] == pytest.approx(400 * 5000 / 1000 / 2.0)
