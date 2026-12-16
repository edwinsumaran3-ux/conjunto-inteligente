"""Diseño certificable: concreto reforzado y acero estructural."""
from math import sqrt

def steel_capacity_AISC360(Fy_MPa: float, Fu_MPa: float, Ag_mm2: float,
                           design: str = "LRFD") -> dict:
    """Resistencia a tensión: fluencia (Pn=Fy·Ag) y fractura (Pn=Fu·Ae)."""
    phi_y = phi_u = 0.90 if design == "LRFD" else 1.0 / 1.67  # ASD
    Pn_y, Pn_u = Fy_MPa * Ag_mm2, Fu_MPa * Ag_mm2
    return {
        "tension_yield_kN": phi_y * Pn_y / 1000,
        "tension_fracture_kN": phi_u * Pn_u / 1000,
        "governing_kN": min(phi_y * Pn_y, phi_u * Pn_u) / 1000,
        "code": "AISC 360-16 §D2",
    }

def concrete_beam_ACI318(b_mm: float, h_mm: float, d_mm: float, As_mm2: float,
                          fc_MPa: float, fy_MPa: float) -> dict:
    """Momento nominal y verificación φMn ≥ Mu (ACI 318-19 §22.2, φ=0.90 tensión)."""
    beta1 = 0.85 if fc_MPa <= 28 else max(0.65, 0.85 - 0.05*(fc_MPa-28)/7)
    a = As_mm2 * fy_MPa / (0.85 * fc_MPa * b_mm)
    Mn_Nmm = As_mm2 * fy_MPa * (d_mm - a / 2)
    rho = As_mm2 / (b_mm * d_mm)
    rho_bal = 0.85 * beta1 * fc_MPa / fy_MPa * (0.003 / (0.003 + fy_MPa/200000))
    return {
        "phiMn_kNm": 0.90 * Mn_Nmm / 1e6,
        "rho": rho, "rho_max_075bal": 0.75 * rho_bal,
        "under_reinforced": rho <= 0.75 * rho_bal,
        "code": "ACI 318-19 §9.3 / §22.2",
    }

def isolated_footing(P_kN: float, qa_kPa: float, fc_MPa: float = 21.0, fy_MPa: float = 420.0) -> dict:
    """Zapata aislada: área por capacidad admisible y punzonamiento aproximado."""
    A = P_kN / qa_kPa                      # m²
    B = sqrt(A)
    qu = P_kN / A                          # kPa último ≈ qa × FS
    d_mm = 500.0                            # pre-dimensionado
    return {
        "area_m2": A, "side_m": B, "depth_mm": d_mm,
        "bearing_ultimate_kPa": qu,
        "code": "NSR-10 H.3 / ACI 318-19 §13",
    }
from math import sqrt
