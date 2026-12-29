import pytest

from backend.app.modules.structural_design_v2.engine.column_interaction import check_column

# 40x40, f'c 28 MPa, fy 420 MPa, 8 #8, recubrimiento 4 cm, estribo #3
SEC = dict(b_m=0.40, h_m=0.40, fc_mpa=28, fy_mpa=420, corner_bar="#8")
AB, AG = 510.0, 400.0 * 400.0                       # mm2
PHI_PN_MAX = 0.65 * 0.80 * (0.85 * 28 * (AG - 8 * AB) + 420 * 8 * AB) / 1000


def hand_point(c):
    """Compatibilidad de deformaciones hecha a mano (N, mm), independiente del motor."""
    a = 0.85 * c
    d1 = 40 + 9.5 + 25.4 / 2
    layers = [(d1, 3), (200.0, 2), (400 - d1, 3)]
    pn = 0.85 * 28 * a * 400
    mn = pn * (200 - a / 2)
    for d, n in layers:
        fs = max(-420.0, min(420.0, 200000 * 0.003 * (c - d) / c))
        force = n * AB * (fs - (0.85 * 28 if d < a else 0.0))
        pn += force
        mn += force * (200 - d)
    return pn / 1e3, mn / 1e6


def test_axial_cap_matches_hand_formula():
    r = check_column(**SEC, pu_kn=1000, mux_knm=0, muy_knm=0)
    assert r["phi_pn_max_kn"] == pytest.approx(PHI_PN_MAX, rel=1e-3)


def test_compression_controlled_point_is_on_the_surface():
    pn, mn = hand_point(300.0)
    r = check_column(**SEC, pu_kn=0.65 * pn, mux_knm=0.65 * mn, muy_knm=0)
    assert r["demand_capacity"] == pytest.approx(1.0, abs=0.01)


def test_square_section_is_symmetric_and_biaxial_is_worse():
    x = check_column(**SEC, pu_kn=1200, mux_knm=150, muy_knm=0)["demand_capacity"]
    y = check_column(**SEC, pu_kn=1200, mux_knm=0, muy_knm=150)["demand_capacity"]
    xy = check_column(**SEC, pu_kn=1200, mux_knm=150, muy_knm=150)["demand_capacity"]
    assert x == pytest.approx(y, rel=1e-3)
    assert xy > x


def test_moment_can_fail_a_column_that_passes_axially():
    r = check_column(**SEC, pu_kn=1500, mux_knm=600, muy_knm=0)
    assert 1500 < r["phi_pn_max_kn"] and not r["ok"]


def test_unknown_bar_is_rejected():
    with pytest.raises(ValueError):
        check_column(**{**SEC, "corner_bar": "#11"}, pu_kn=1, mux_knm=0, muy_knm=0)


def test_nonfinite_demands_and_impossible_cover_are_rejected():
    with pytest.raises(ValueError, match="finitas"):
        check_column(**SEC, pu_kn=float("nan"), mux_knm=0, muy_knm=0)
    with pytest.raises(ValueError, match="recubrimiento"):
        check_column(**SEC, cover_m=0.20, pu_kn=1, mux_knm=0, muy_knm=0)


def test_result_identifies_upstream_code_and_never_claims_nsr_compliance():
    result = check_column(**SEC, pu_kn=500, mux_knm=30, muy_knm=20)
    assert result["code_profile"] == "ACI 318-25"
    assert result["nsr10_compliant"] is False
