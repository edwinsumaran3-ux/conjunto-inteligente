"""Cálculo eléctrico: demanda NEC, caída de tensión, protecciones, cortocircuito."""
from math import sqrt

def demand_NEC(areas_m2: list[float], va_m2: float = 32.0) -> float:
    """Carga general NEC 220.12: 32 VA/m² (vivienda), primeros 3000 VA al 100%, resto 35%."""
    total_va = sum(a * va_m2 for a in areas_m2)
    first = min(total_va, 3000)
    return first + max(0.0, total_va - 3000) * 0.35

def voltage_drop_1ph(I_A: float, L_m: float, S_mm2: float, V: float = 120.0,
                      rho: float = 0.0172) -> float:
    """Caída monofásica % (cobre, 75°C). Criterio NEC 215.2(A)(1): ≤ 3%."""
    dV = 2 * rho * L_m * I_A / S_mm2
    return 100 * dV / V

def voltage_drop_3ph(I_A: float, L_m: float, S_mm2: float, V_LL: float = 208.0,
                     rho: float = 0.0172, pf: float = 0.9) -> float:
    return 100 * sqrt(3) * rho * L_m * I_A * pf / (S_mm2 * V_LL)

def breaker_size(I_A: float) -> int:
    """Interruptor normalizado superior (NEC 240.4)."""
    std = [15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175, 200]
    return next((b for b in std if b >= I_A), 225)

def conductor_ampacity(AWG_table: dict[int, float], I_A: float, term_temp: int = 75) -> int:
    """AWG mínimo por ampacidad a 75°C (NEC 310.16)."""
    for awg, amp in sorted(AWG_table.items(), reverse=True):
        if amp >= I_A:
            return awg
    raise ValueError("fuera de rango")

def short_circuit_ka(S_kVA: float, V_LL_kV: float, Z_pct: float = 5.0) -> float:
    """Icc simétrico aproximado en el transformador."""
    I_nom = S_kVA / (sqrt(3) * V_LL_kV)
    return I_nom * 100 / Z_pct / 1000  # kA
