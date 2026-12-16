"""Dimensionamiento hidráulico verificable: Hazen-Williams, bomba, NPSH."""
from math import pi, sqrt

def hazen_williams_flow(D_m: float, S: float, C: float = 130.0) -> float:
    """Caudal (m³/s) por pendiente hidráulica S (piezométrica/L)."""
    return 0.2785 * C * D_m**2.63 * S**0.54

def required_diameter(Q_m3s: float, L_m: float, hf_max_m: float, C: float = 130.0) -> float:
    """Diámetro mínimo para pérdida hf_max en longitud L (iteración directa)."""
    S = hf_max_m / L_m
    return (Q_m3s / (0.2785 * C * S**0.54)) ** (1 / 2.63)

def pressure_drop(Q_m3s: float, D_m: float, L_m: float, C: float = 130.0) -> float:
    A = pi * D_m**2 / 4
    V = Q_m3s / A
    S = (V / (0.354 * C * D_m**0.63)) ** (1 / 0.54)
    return S * L_m  # m.c.a.

def npsh_available(P_atm_kPa: float, P_vapor_kPa: float, Hs_m: float,
                   hf_suction_m: float, gamma: float = 9.81) -> float:
    """NPSH disponible = Patm/γ - Pv/γ ± Hs - hf succión."""
    return (P_atm_kPa - P_vapor_kPa)/gamma + Hs_m - hf_suction_m

def fire_standpipe(demand_Lmin: float = 1893) -> dict:
    """Columna de hidrantes NFPA 14: ≥ 100 mm, presión residual ≥ 6.9 bar en el punto más desfavorable."""
    D = max(0.10, required_diameter(demand_Lmin/60000, 100, 40))
    return {"diameter_m": round(D, 3), "std_DN": "DN100" if D <= 0.115 else "DN150",
            "residual_min_bar": 6.9, "code": "NFPA 14 §7.1"}
