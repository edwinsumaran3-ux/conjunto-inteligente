"""Interacción biaxial P-Mx-My de columnas rectangulares (estribos), factores Ø de ACI 318.

Adaptador en unidades SI sobre el motor de STRUCTURAL DESIGN (ver vendor/LICENSE).
Resultado PRELIMINAR: no incluye esbeltez, cortante, confinamiento sísmico ni
combinaciones de carga. Las demandas deben llegar ya mayoradas (NSR-10 B.2.4).
Convención: Pu > 0 es compresión; Mux comprime hacia +y (h); Muy hacia +x (b).
"""
from __future__ import annotations

import math

from .vendor.motor.columnas.config import ACEROS, Diametro, Norma
from .vendor.motor.columnas.interaccion import MotorInteraccion
from .vendor.motor.columnas.materiales import Materiales
from .vendor.motor.columnas.secciones import SeccionRectangular

_KGF_CM2_POR_MPA = 10.197162
_KN_POR_TONF = 9.80665

# El catálogo de origen es peruano y no trae la barra #7.
ACEROS.setdefault("#7", Diametro("#7", 3.87, 2.222))
_BARRAS = {"#3": 'Ø3/8"', "#4": 'Ø1/2"', "#5": 'Ø5/8"', "#6": 'Ø3/4"', "#7": "#7", "#8": 'Ø1"'}


def check_column(
    *, b_m: float, h_m: float, fc_mpa: float, fy_mpa: float,
    pu_kn: float, mux_knm: float, muy_knm: float,
    corner_bar: str = "#6", bars_per_b_face: int = 1, bars_per_h_face: int = 1,
    side_bar: str | None = None, tie_bar: str = "#3", cover_m: float = 0.04,
) -> dict:
    """bars_per_*_face: barras intermedias por cara, sin contar las de esquina."""
    numeric_inputs = (b_m, h_m, fc_mpa, fy_mpa, pu_kn, mux_knm, muy_knm, cover_m)
    if not all(math.isfinite(value) for value in numeric_inputs):
        raise ValueError("Todas las dimensiones, propiedades y demandas deben ser finitas.")
    if min(b_m, h_m, fc_mpa, fy_mpa, cover_m) <= 0:
        raise ValueError("Dimensiones, materiales y recubrimiento deben ser positivos.")
    if cover_m * 2 >= min(b_m, h_m):
        raise ValueError("El recubrimiento debe ser menor que la mitad de cada dimensión.")
    if any(
        isinstance(count, bool) or not isinstance(count, int) or count < 0
        for count in (bars_per_b_face, bars_per_h_face)
    ):
        raise ValueError("La cantidad de barras no puede ser negativa.")
    try:
        corner, side, tie = (_BARRAS[x] for x in (corner_bar, side_bar or corner_bar, tie_bar))
    except KeyError as exc:
        raise ValueError(f"Barra no soportada: {exc.args[0]}") from None

    section = SeccionRectangular(
        b_m * 100, h_m * 100, cover_m * 100, corner,
        laterales_x=(bars_per_b_face, side), laterales_y=(bars_per_h_face, side), estribo=tie,
    )
    material = Materiales(
        fc=fc_mpa * _KGF_CM2_POR_MPA, fy=fy_mpa * _KGF_CM2_POR_MPA,
        Es=200000 * _KGF_CM2_POR_MPA,
    )
    engine = MotorInteraccion(section, material, norma=Norma.ACI318)
    ratio = float(engine.dc_superficie(
        pu_kn / _KN_POR_TONF, mux_knm / _KN_POR_TONF, muy_knm / _KN_POR_TONF))
    rho = engine.Ast / engine.Ag
    rho_ok = 0.01 <= rho <= 0.08
    return {
        "code_profile": Norma.ACI318.value,
        "nsr10_compliant": False,
        "demand_capacity": ratio,
        "phi_pn_max_kn": engine.capacidad_axial["phiPn_max"] * _KN_POR_TONF,
        "steel_ratio": rho,
        "steel_ratio_ok": rho_ok,
        "ok": bool(ratio <= 1.0 and rho_ok),
        "status": "DRAFT",
        "professional_validation_required": True,
    }
