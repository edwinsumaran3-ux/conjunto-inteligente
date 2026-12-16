"""RC beam design, ACI 318-19 Ch. 9 / 22 (rectangular, singly reinforced).

Depth-block (Whitney) iteration; phi per §21.2.2 (tension-controlled check).
"""
from __future__ import annotations
import math
from app.engine.loads import LoadSet, governing_wu
from app.schemas import BeamDesignResult, BeamSpan, MaterialSpec


def _parse_section(section: str) -> tuple[float, float]:
    w, h = section.split("x")
    return float(w), float(h)


def beta1(fc: float) -> float:
    return max(0.65, min(0.85, 0.85 - 0.05 * (fc - 28) / 7))


def phi_moment(b_m: float, d_m: float, as_cm2: float, fc: float, fy: float,
               cover_m: float = 0.05) -> float:
    """Nominal moment capacity kN·m for singly-reinforced rectangular section."""
    As = as_cm2 / 1e4           # m²
    a = As * fy * 1e6 / (0.85 * fc * 1e6 * b_m)   # m, Whitney stress block (fy,fc in MPa)
    a = min(a, 0.85 * d_m)
    Mn = As * fy * 1e6 * (d_m - a / 2) / 1e3      # N·m -> kN·m
    # strain-controlled check for phi (ACI 318-19 21.2)
    eps_t = 0.003 * (d_m - a / beta1(fc)) / max(a / beta1(fc), 1e-6)
    if eps_t >= 0.005:
        phi = 0.90
    elif eps_t >= 0.002:
        phi = 0.65 + (eps_t - 0.002) * (0.25 / 0.003)
    else:
        phi = 0.65
    return phi * Mn


def required_as(mu_knm: float, b_m: float, d_m: float, fc: float, fy: float) -> float:
    """Solve As via quadratic of Whitney block: Mu = phi·As·fy·(d − a/2)."""
    mu = mu_knm * 1e6                       # N·mm  (mu in N·mm, b,d in mm)
    b, d = b_m * 1000, d_m * 1000
    Rn = mu / (0.90 * b * d * d)            # MPa, assume tension-controlled first pass
    ratio = (0.85 * fc / fy) * (1 - math.sqrt(max(0.0, 1 - 2 * Rn / (0.85 * fc))))
    as_mm2 = ratio * b * d
    return max(as_mm2, 1e-6)                # cm² path handled by caller (mm²→cm²)


def design_beam(span: BeamSpan, loads: LoadSet, mat: MaterialSpec,
                cover_m: float = 0.05) -> BeamDesignResult:
    b_m, h_m = _parse_section(span.section)
    d_m = h_m - cover_m - 0.006             # stirrup + half bar
    wu_kpa = governing_wu(loads)[1]
    wu_knm = wu_kpa * span.tributary_width_m            # kN/m
    wu_knm += 1.2 * mat.unit_weight_concrete_kn_m3 * b_m * h_m   # peso propio
    mu_knm = wu_knm * span.span_m ** 2 / 8.0            # simple-span envelope

    as_req_mm2 = required_as(mu_knm, b_m, d_m, mat.concrete_fc_mpa, mat.steel_fy_mpa)
    as_req_cm2 = as_req_mm2 / 100.0

    # ACI 318-19 9.6.1.2 As,min = max(0.25·sqrt(fc)/fy, 1.4/fy)·bw·d
    rho_min = max(0.25 * math.sqrt(mat.concrete_fc_mpa) / mat.steel_fy_mpa,
                  1.4 / mat.steel_fy_mpa)
    as_min_cm2 = rho_min * b_m * 1000 * d_m * 1000 / 100.0 / 1000.0  # cm²
    # above yields mm²→cm²: bw·d (mm²) × rho; simplify:
    as_min_cm2 = rho_min * (b_m * 1000) * (d_m * 1000) / 100.0

    as_prov_cm2 = max(as_req_cm2, as_min_cm2)
    # Round to commercial bars (assume #5 = 1.98 cm²) — provided in 2 layers
    bar_cm2, n = 1.98, 2
    while n * bar_cm2 < as_prov_cm2:
        n += 1
    as_prov_cm2 = n * bar_cm2

    phi_mn = phi_moment(b_m, d_m, as_prov_cm2, mat.concrete_fc_mpa, mat.steel_fy_mpa)
    util = mu_knm / phi_mn if phi_mn > 0 else 9.99

    # Shear — ACI 318-19 22.5: Vu = wu·L/2, phi Vc = 0.17·sqrt(fc)·bw·d
    vu = wu_knm * span.span_m / 2.0
    vc = 0.17 * math.sqrt(mat.concrete_fc_mpa) * (b_m * 1000) * (d_m * 1000) / 1000.0
    phi_vc = 0.75 * vc
    if vu <= phi_vc:
        stirrups = "Estr. #3 @ 0.20 m (min, ACI 9.6.3)"
    else:
        # required Av/s: (Vu - phiVc)/(phi·fy·d)
        avs = (vu - phi_vc) * 1e3 / (0.75 * mat.steel_fy_mpa * (d_m * 1000))  # mm²/mm
        s_mm = min(2 * 71.0 / avs, d_m * 1000 / 2, 600.0)                      # 2 legs #3
        stirrups = f"Estr. #3 @ {s_mm/1000:.3f} m"

    a = as_prov_cm2 * 100 * mat.steel_fy_mpa / (0.85 * mat.concrete_fc_mpa * b_m * 1000)
    c = a / beta1(mat.concrete_fc_mpa)
    ductile = 0.003 * (d_m * 1000 - c) / c >= mat.steel_fy_mpa / 200000 + 0.003
    shear_ok = vu / 0.75 - vc <= 0.66 / 0.17 * vc
    if not shear_ok:
        stirrups = "SECCIÓN INSUFICIENTE por cortante"
    return BeamDesignResult(
        beam_id=span.id, span_m=span.span_m, wu_knm=round(wu_knm, 3),
        mu_knm=round(mu_knm, 3), phi_mn_knm=round(phi_mn, 3),
        utilization=round(util, 3), as_req_cm2=round(as_req_cm2, 2),
        as_min_cm2=round(as_min_cm2, 2), as_prov_cm2=round(as_prov_cm2, 2),
        stirrups=stirrups, ok=util <= 1.0 and ductile and shear_ok)
