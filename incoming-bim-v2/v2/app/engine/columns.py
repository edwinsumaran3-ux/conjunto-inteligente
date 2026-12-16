"""RC column axial design, ACI 318-19 Ch. 22 (tied, concentric-simplified)."""
from __future__ import annotations
import math
from app.schemas import ColumnDesignResult, ColumnSpec, MaterialSpec


def _parse(section: str) -> tuple[float, float]:
    w, h = section.split("x")
    return float(w), float(h)


def design_column(col: ColumnSpec, floors: int, mat: MaterialSpec) -> ColumnDesignResult:
    b, h = _parse(col.section)
    Ag = b * h                                          # m²
    # factored axial: 1.2·(tributary dead est.) + 1.6·(live est.) ≈ 1.4×service
    pu = 1.4 * col.axial_load_kn * max(1, floors)
    # ACI 318-19 22.4.2 nominal axial (tied, concentric, simplified):
    # Pn,max = 0.80·(0.85·fc·(Ag−Ast) + fy·Ast); phi = 0.65
    rho_g = 0.02                                        # 1% ≤ ρ ≤ 8% (ACI 10.6.1.1)
    Ast = rho_g * Ag * 1e6                              # mm²
    fc, fy = mat.concrete_fc_mpa, mat.steel_fy_mpa
    Pn = 0.80 * (0.85 * fc * (Ag * 1e6 - Ast) + fy * Ast) / 1000.0   # kN
    phi_Pn = 0.65 * Pn
    util = pu / phi_Pn if phi_Pn > 0 else 9.99

    bar_cm2 = 5.10                                      # #8
    n = max(4, math.ceil(rho_g * Ag * 1e6 / (bar_cm2 * 100)))
    ties = "#3 @ 0.10 m (ACI 25.7.2: s ≤ min(16db, 48dtie, menor dim/2))"

    return ColumnDesignResult(
        column_id=col.id, pu_kn=round(pu, 1), phi_pn_kn=round(phi_Pn, 1),
        utilization=round(util, 3), longitudinal_bars=f"{n} barras #8",
        ties=ties, ok=util <= 1.0)
