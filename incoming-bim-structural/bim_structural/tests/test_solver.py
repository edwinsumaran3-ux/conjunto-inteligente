"""Verificación del solver contra soluciones analíticas cerradas (Euler-Bernoulli).

Cada prueba compara con una fórmula de libro; si una falla, el solver NO debe usarse hasta corregirla.
"""
import numpy as np
import pytest

from bim_structural import (LoadCase, Material, Member, MechanismError, Model, ModelError,
                            Section, Solver, Support, combine)

E, NU = 2.0e11, 0.3
G = E / (2 * (1 + NU))
A, IY, IZ, J = 0.01, 8.0e-5, 5.0e-5, 3.0e-5  # IY != IZ a propósito: distingue los dos planos de flexión
L = 4.0


def base_model():
    m = Model()
    m.add_material(Material("S", E, NU, density=7850.0))
    m.add_section(Section("sec", A, IY, IZ, J))
    return m


def cantilever(extra=None):
    m = base_model()
    m.add_node("A", 0, 0, 0)
    m.add_node("B", L, 0, 0)
    m.add_member(Member("M1", "A", "B", "S", "sec", **(extra or {})))
    m.add_support(Support.fixed_all("A"))
    return m


# ---------------------------------------------------------------------------
def test_cantilever_tip_load_z():
    P = 10e3
    s = Solver(cantilever())
    r = s.solve_case(LoadCase("P", nodal={"B": (0, 0, -P, 0, 0, 0)}))
    u = r.displacement("B")
    assert u[2] == pytest.approx(-P * L**3 / (3 * E * IY), rel=1e-10)
    assert u[4] == pytest.approx(P * L**2 / (2 * E * IY), rel=1e-10)  # θy = -dw/dx
    R = r.reaction("A")
    assert R[2] == pytest.approx(P, rel=1e-10)
    assert R[4] == pytest.approx(-P * L, rel=1e-10)


def test_cantilever_tip_load_y_uses_Iz():
    P = 10e3
    s = Solver(cantilever())
    r = s.solve_case(LoadCase("P", nodal={"B": (0, -P, 0, 0, 0, 0)}))
    u = r.displacement("B")
    assert u[1] == pytest.approx(-P * L**3 / (3 * E * IZ), rel=1e-10)
    assert u[5] == pytest.approx(-P * L**2 / (2 * E * IZ), rel=1e-10)
    assert r.reaction("A")[5] == pytest.approx(P * L, rel=1e-10)


def test_axial_and_torsion():
    s = Solver(cantilever())
    r = s.solve_case(LoadCase("N", nodal={"B": (50e3, 0, 0, 7e3, 0, 0)}))
    u = r.displacement("B")
    assert u[0] == pytest.approx(50e3 * L / (E * A), rel=1e-12)
    assert u[3] == pytest.approx(7e3 * L / (G * J), rel=1e-12)


def test_cantilever_self_weight():
    s = Solver(cantilever())
    r = s.solve_case(LoadCase("SW", self_weight=True))
    w = 7850.0 * A * 9.80665
    assert r.displacement("B")[2] == pytest.approx(-w * L**4 / (8 * E * IY), rel=1e-10)


def test_simply_supported_udl_midspan():
    w = 12e3
    m = base_model()
    for n, x in (("A", 0), ("C", L / 2), ("B", L)):
        m.add_node(n, x, 0, 0)
    m.add_member(Member("M1", "A", "C", "S", "sec"))
    m.add_member(Member("M2", "C", "B", "S", "sec"))
    m.add_support(Support("A", (True, True, True, True, False, False)))
    m.add_support(Support("B", (False, True, True, False, False, False)))
    s = Solver(m)
    r = s.solve_case(LoadCase("w", member_global_q={"M1": (0, 0, -w), "M2": (0, 0, -w)}))
    assert r.displacement("C")[2] == pytest.approx(-5 * w * L**4 / (384 * E * IY), rel=1e-10)
    assert r.reaction("A")[2] == pytest.approx(w * L / 2, rel=1e-10)
    assert r.reaction("B")[2] == pytest.approx(w * L / 2, rel=1e-10)
    d = s.member_diagram(r, "M1")
    assert np.max(np.abs(d["My"])) == pytest.approx(w * L**2 / 8, rel=1e-10)  # en el nudo central
    assert d["My"][-1] < 0  # convención: sagging con gravedad -z => My < 0
    assert abs(d["Vz"][0]) == pytest.approx(w * L / 2, rel=1e-10)
    assert abs(s.member_diagram(r, "M2")["My"][-1]) < 1e-6 * w * L**2


def test_fixed_fixed_udl_moments_and_deflection():
    w = 12e3
    m = base_model()
    for n, x in (("A", 0), ("C", L / 2), ("B", L)):
        m.add_node(n, x, 0, 0)
    m.add_member(Member("M1", "A", "C", "S", "sec"))
    m.add_member(Member("M2", "C", "B", "S", "sec"))
    m.add_support(Support.fixed_all("A"))
    m.add_support(Support.fixed_all("B"))
    s = Solver(m)
    r = s.solve_case(LoadCase("w", member_global_q={"M1": (0, 0, -w), "M2": (0, 0, -w)}))
    assert r.displacement("C")[2] == pytest.approx(-w * L**4 / (384 * E * IY), rel=1e-10)
    d1 = s.member_diagram(r, "M1")
    assert abs(d1["My"][0]) == pytest.approx(w * L**2 / 12, rel=1e-10)  # momento de empotramiento
    assert abs(d1["My"][-1]) == pytest.approx(w * L**2 / 24, rel=1e-10)  # momento a centro de luz
    assert d1["My"][0] * d1["My"][-1] < 0  # cambio de signo: apoyo vs. centro


def test_release_hinge_gerber_beam():
    """A empotrado, rótula en B (extremo j de M1), apoyo móvil en C, carga P en B => R_C=0, M_A=P*a."""
    P, a = 20e3, 3.0
    m = base_model()
    m.add_node("A", 0, 0, 0)
    m.add_node("B", a, 0, 0)
    m.add_node("C", 2 * a, 0, 0)
    m.add_member(Member("M1", "A", "B", "S", "sec", releases_j=("ry",)))
    m.add_member(Member("M2", "B", "C", "S", "sec"))
    m.add_support(Support.fixed_all("A"))
    m.add_support(Support("C", (False, True, True, False, False, False)))
    s = Solver(m)
    r = s.solve_case(LoadCase("P", nodal={"B": (0, 0, -P, 0, 0, 0)}))
    assert r.reaction("C")[2] == pytest.approx(0.0, abs=1e-6)
    assert r.reaction("A")[2] == pytest.approx(P, rel=1e-9)
    assert r.reaction("A")[4] == pytest.approx(-P * a, rel=1e-9)
    assert r.displacement("B")[2] == pytest.approx(-P * a**3 / (3 * E * IY), rel=1e-9)
    # momento en la rótula es cero en M1 (extremo j) y en M2 (extremo i)
    assert abs(r.end_forces["M1"][10]) < 1e-9
    assert abs(r.end_forces["M2"][4]) < 1e-6
    assert s.equilibrium_residual(r)["force_rel"] < 1e-10


def test_rotation_invariance_space_frame():
    """Rotar toda la estructura (geometría, cargas, ejes locales) rota los resultados igual."""
    rng = np.random.default_rng(7)
    pts = {"A": (0, 0, 0), "B": (0, 0, 3.0), "C": (4.0, 0, 3.5), "D": (4.0, 3.0, 3.0), "E": (4.0, 3.0, 0)}
    refs = {"M1": (1, 0, 0), "M2": (0, 1, 0), "M3": (0, 0, 1), "M4": (1, 0, 0)}
    conn = {"M1": ("A", "B"), "M2": ("B", "C"), "M3": ("C", "D"), "M4": ("D", "E")}
    loads = {"C": rng.normal(size=6) * 1e4, "D": rng.normal(size=6) * 1e4}

    def run(Q):
        m = base_model()
        for n, p in pts.items():
            m.add_node(n, *(Q @ np.array(p, float)))
        for mid, (i, j) in conn.items():
            m.add_member(Member(mid, i, j, "S", "sec", ref_vector=tuple(Q @ np.array(refs[mid], float))))
        m.add_support(Support.fixed_all("A"))
        m.add_support(Support.pinned("E"))
        s = Solver(m)
        r = s.solve_case(LoadCase("x", nodal={k: tuple(np.r_[Q @ v[:3], Q @ v[3:]]) for k, v in loads.items()}))
        return r

    th = 0.7
    Q = np.array([[np.cos(th), -np.sin(th), 0], [np.sin(th), np.cos(th), 0], [0, 0, 1]])
    Q = Q @ np.array([[1, 0, 0], [0, np.cos(0.4), -np.sin(0.4)], [0, np.sin(0.4), np.cos(0.4)]])
    r0, r1 = run(np.eye(3)), run(Q)
    for k, n in enumerate(r0.node_ids):
        assert Q @ r0.u[k, :3] == pytest.approx(r1.u[k, :3], rel=1e-8, abs=1e-12)
        assert Q @ r0.u[k, 3:] == pytest.approx(r1.u[k, 3:], rel=1e-8, abs=1e-12)
    for mid in conn:  # fuerzas locales idénticas
        assert r0.end_forces[mid] == pytest.approx(r1.end_forces[mid], rel=1e-8, abs=1e-6)


def test_global_equilibrium_random_frame():
    rng = np.random.default_rng(11)
    m = base_model()
    N = 8
    pts = rng.uniform(0, 6, size=(N, 3))
    for i, p in enumerate(pts):
        m.add_node(f"n{i}", *p)
    k = 0
    for i in range(N):
        for j in (i + 1, i + 2):
            if j < N:
                m.add_member(Member(f"m{k}", f"n{i}", f"n{j}", "S", "sec", ref_vector=tuple(rng.normal(size=3))))
                k += 1
    m.add_support(Support.fixed_all("n0"))
    m.add_support(Support.pinned("n1"))
    s = Solver(m)
    case = LoadCase(
        "rnd",
        nodal={f"n{i}": tuple(rng.normal(size=6) * 1e3) for i in range(2, N)},
        member_global_q={"m3": tuple(rng.normal(size=3) * 1e3), "m5": tuple(rng.normal(size=3) * 1e3)},
        self_weight=True,
    )
    r = s.solve_case(case)
    eq = s.equilibrium_residual(r)
    assert eq["force_rel"] < 1e-9 and eq["moment_rel"] < 1e-9


def test_superposition_matches_direct_solution():
    s = Solver(cantilever())
    D = s.solve_case(LoadCase("D", nodal={"B": (0, 0, -5e3, 0, 0, 0)}, self_weight=True))
    Lv = s.solve_case(LoadCase("L", nodal={"B": (0, 0, -8e3, 0, 0, 0)}))
    combo = combine([(1.2, D), (1.6, Lv)], "1.2D+1.6L")
    w = 1.2 * 7850.0 * A * 9.80665
    direct = s.solve_case(LoadCase("direct", nodal={"B": (0, 0, -(1.2 * 5e3 + 1.6 * 8e3), 0, 0, 0)},
                                   member_global_q={"M1": (0, 0, -w)}))
    assert combo.u == pytest.approx(direct.u, rel=1e-12)
    assert combo.end_forces["M1"] == pytest.approx(direct.end_forces["M1"], rel=1e-10, abs=1e-6)


# --- Robustez / validación ----------------------------------------------------
def test_mechanism_detected():
    m = base_model()
    m.add_node("A", 0, 0, 0)
    m.add_node("B", L, 0, 0)
    m.add_member(Member("M1", "A", "B", "S", "sec"))
    m.add_support(Support.pinned("A"))  # rotaciones libres: mecanismo
    with pytest.raises(MechanismError):
        Solver(m)


def test_double_torsion_release_rejected():
    m = cantilever(dict(releases_i=("rx",), releases_j=("rx",)))
    with pytest.raises(ModelError):
        Solver(m)


@pytest.mark.parametrize("bad", ["no_support", "orphan", "dup_node", "bad_section"])
def test_model_validation(bad):
    m = cantilever()
    if bad == "no_support":
        m.supports.clear()
    elif bad == "orphan":
        m.add_node("Z", 9, 9, 9)
    elif bad == "dup_node":
        with pytest.raises(ModelError):
            m.add_node("A", 1, 1, 1)
        return
    elif bad == "bad_section":
        m.members["M1"].section = "nope"
    with pytest.raises(ModelError):
        Solver(m)


def test_material_and_section_validation():
    with pytest.raises(ModelError):
        Material("x", -1.0, 0.3)
    with pytest.raises(ModelError):
        Section("x", 0.0, 1, 1, 1)
    sec = Section.rectangular("r", 0.3, 0.5)
    assert sec.Iy == pytest.approx(0.3 * 0.5**3 / 12)
    assert 0 < sec.J < sec.Iy + sec.Iz
