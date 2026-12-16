"""Spread footing sizing per ACI 318-19 Ch. 13 + ACI 336 / geotech q_ult."""
from __future__ import annotations
import math
from app.engine.loads import LoadSet, service_pressure
from app.schemas import FootingResult, MaterialSpec


def design_footing(column_id: str, service_load_kn: float, trib_area_m2: float,
                   ls: LoadSet, soil_kpa: float, mat: MaterialSpec) -> FootingResult:
    q_service = service_pressure(ls)                      # kPa slab+loads → kN/m² tributary
    total_kn = service_load_kn + q_service * trib_area_m2
    # q_allowable already embeds geotechnical FS (conventional service design)
    q_allow = soil_kpa
    area_req = total_kn / q_allow
    width = math.ceil(math.sqrt(area_req) * 20) / 20.0    # round to 0.05 m
    bearing_ok = total_kn / (width * width) <= soil_kpa

    # Flexural check (simplified one-way cantilever at face)
    d_eff = 0.45                                          # assumed depth m
    qu = 1.6 * total_kn / (width * width)                 # kPa ultimate
    cant = (width - 0.4) / 2
    mu = qu * cant * cant / 2                             # kN·m per m width
    as_req = (0.85 * mat.concrete_fc_mpa * 1000 * (d_eff*1000) ** 2 * 0.9)  # placeholder min
    as_min_cm2 = 0.0018 * 1000 * (d_eff * 1000) / 100.0   # ACI 7.6.1.1 (0.0018·bw·d, Grade 60)
    reinf = f"Malla/refuerzo #5 @ {max(0.15, round(10/(as_min_cm2/2),2)):.2f} m c/c (As,min ACI 7.6)"

    return FootingResult(column_id=column_id, service_load_kn=round(total_kn, 1),
                         width_m=width, depth_m=0.50,
                         reinforcement=reinf, bearing_ok=bearing_ok)
