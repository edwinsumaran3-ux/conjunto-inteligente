import numpy as np
import pytest

from bim_structural import (LoadCase, Material, Member, Model, Section, Solver, Support,
                            build_combinations, envelope_member, nsr10_strength_combinations)


def make_solver():
    m = Model()
    m.add_material(Material("S", 2e11, 0.3, 7850.0))
    m.add_section(Section("sec", 0.01, 8e-5, 5e-5, 3e-5))
    m.add_node("A", 0, 0, 0)
    m.add_node("B", 4, 0, 0)
    m.add_member(Member("M1", "A", "B", "S", "sec"))
    m.add_support(Support.fixed_all("A"))
    return Solver(m)


def test_nsr10_definitions_match_table():
    defs = {d.name: d.terms for d in nsr10_strength_combinations()}
    assert defs["B.2.4-1"] == {"D": 1.4, "F": 1.4}
    assert defs["B.2.4-5"] == {"D": 1.2, "E": 1.0, "L": 1.0}
    assert defs["B.2.4-6"] == {"D": 0.9, "W": 1.6, "H": 1.6}
    assert defs["B.2.4-7"] == {"D": 0.9, "E": 1.0, "H": 1.6}
    assert defs["B.2.4-3[Lr,W]"] == {"D": 1.2, "Lr": 1.6, "W": 0.8}
    red = {d.name: d.terms for d in nsr10_strength_combinations(l_reduced=True)}
    assert red["B.2.4-5"]["L"] == 0.5 and red["B.2.4-2[Lr]"]["L"] == 1.6  # la excepción NO toca B.2.4-2


def test_envelope_and_governing_combo():
    s = make_solver()
    D = s.solve_case(LoadCase("D", nodal={"B": (0, 0, -5e3, 0, 0, 0)}))
    L = s.solve_case(LoadCase("L", nodal={"B": (0, 0, -8e3, 0, 0, 0)}))
    combos = build_combinations({"D": [D], "L": [L]})
    names = [c.name for c in combos]
    assert any(n.startswith("B.2.4-1") for n in names) and any(n.startswith("B.2.4-2") for n in names)
    env = envelope_member(s, combos, "M1")
    # momento máximo en el empotramiento: 1.2D+1.6L (=18.8 kN) gobierna sobre 1.4D (=7 kN)
    assert env["My"]["max_combo"].startswith("B.2.4-2") or env["My"]["min_combo"].startswith("B.2.4-2")
    assert max(abs(env["My"]["max"]), abs(env["My"]["min"])) == pytest.approx((1.2 * 5e3 + 1.6 * 8e3) * 4, rel=1e-9)


def test_wind_directions_generate_separate_combos():
    s = make_solver()
    D = s.solve_case(LoadCase("D", self_weight=True))
    Wp = s.solve_case(LoadCase("W+", nodal={"B": (0, 3e3, 0, 0, 0, 0)}))
    Wm = s.solve_case(LoadCase("W-", nodal={"B": (0, -3e3, 0, 0, 0, 0)}))
    combos = build_combinations({"D": [D], "W": [Wp, Wm]})
    six = [c for c in combos if c.name.startswith("B.2.4-6")]
    assert len(six) == 2


def test_api_roundtrip():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from bim_structural.api import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    body = {
        "materials": [{"name": "S", "E": 2e11, "nu": 0.3, "density": 7850}],
        "sections": [{"name": "sec", "A": 0.01, "Iy": 8e-5, "Iz": 5e-5, "J": 3e-5}],
        "nodes": [{"id": "A", "x": 0, "y": 0, "z": 0}, {"id": "B", "x": 4, "y": 0, "z": 0}],
        "members": [{"id": "M1", "ni": "A", "nj": "B", "material": "S", "section": "sec"}],
        "supports": [{"node": "A", "fixed": [True] * 6}],
        "cases": [
            {"name": "D", "role": "D", "nodal": {"B": [0, 0, -5000, 0, 0, 0]}},
            {"name": "L", "role": "L", "nodal": {"B": [0, 0, -8000, 0, 0, 0]}},
        ],
    }
    r = c.post("/structural/solve", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["cases"][0]["equilibrium"]["force_rel"] < 1e-9
    assert "M1" in out["envelopes"]
    bad = dict(body, supports=[])
    assert c.post("/structural/solve", json=bad).status_code == 422
