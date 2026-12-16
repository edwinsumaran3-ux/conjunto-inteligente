"""Spread footing sizing per ACI 318-19 Ch. 13 + ACI 336 / geotech q_ult."""
from __future__ import annotations
import math
from app.engine.loads import LoadSet, service_pressure
from app.schemas import FootingResult, MaterialSpec


def design_footing(column_id: str, service_load_kn: float, trib_area_m2: float,
                   ls: LoadSet, soil_kpa: float, mat: MaterialSpec,
                   floors: int = 1, col_m: float = 0.40) -> FootingResult:
    """Zapata cuadrada, columna interior, sin momento. Supone 1.2 m de desplante."""
    P = max(service_load_kn, service_pressure(ls) * trib_area_m2) * max(1, floors)
    q_net = soil_kpa - 22.0 * 1.2                       # descuenta relleno + zapata
    if q_net <= 0:
        return FootingResult(column_id=column_id, service_load_kn=round(P, 1), width_m=0,
                             depth_m=0, reinforcement="SIN SOLUCIÓN: suelo insuficiente", bearing_ok=False)
    B = math.ceil(math.sqrt(P / q_net) * 20) / 20
    qu, fc, fy = 1.4 * P / B**2, mat.concrete_fc_mpa, mat.steel_fy_mpa
    cant = max((B - col_m) / 2, 0)
    for h_mm in range(400, 2001, 50):
        d = h_mm - 85
        dm, rf = d / 1000, math.sqrt(fc) * 1000         # kPa
        ls_f = min(1.0, math.sqrt(2 / (1 + 0.004 * d)))
        # punzonamiento (22.6)
        v2 = qu * max(B**2 - (col_m + dm)**2, 0)
        phi2 = 0.75 * 0.33 * ls_f * rf * 4 * (col_m + dm) * dm
        # flexión por metro
        Rn = qu * cant**2 / 2 * 1e6 / (0.9 * 1000 * d * d)
        disc = 1 - 2 * Rn / (0.85 * fc)
        if disc <= 0: continue
        As = max(0.85 * fc / fy * (1 - math.sqrt(disc)) * 1000 * d, 0.0018 * 1000 * h_mm)
        # cortante en una dirección sin estribos (tabla 22.5.5.1c)
        v1 = qu * B * max(cant - dm, 0)
        phi1 = 0.75 * 0.66 * ls_f * (As / (1000 * d)) ** (1 / 3) * rf * B * dm
        sep = math.floor(min(199 * 1000 / As, 3 * h_mm, 450) / 25) * 25
        if v2 <= phi2 and v1 <= phi1 and sep >= 100:
            return FootingResult(column_id=column_id, service_load_kn=round(P, 1), width_m=B,
                                 depth_m=h_mm / 1000, bearing_ok=True,
                                 reinforcement=f"#5 @ {sep/1000:.3f} m en ambas direcciones, inferior")
    return FootingResult(column_id=column_id, service_load_kn=round(P, 1), width_m=B,
                         depth_m=2.0, reinforcement="SIN SOLUCIÓN hasta h=2.0 m", bearing_ok=False)
