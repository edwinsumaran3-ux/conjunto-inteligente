"""Combinaciones de carga de diseño por el método de resistencia (LRFD) según NSR-10 Título B, B.2.4.2.

Transcritas de B.2.4.2 (B.2.4-1 … B.2.4-7) y su excepción B.2.4.2.2 (factor de L = 0.5):
    1) 1.4(D+F)
    2) 1.2(D+F+T) + 1.6(L+H) + 0.5(Lr | G | Le)
    3) 1.2D + 1.6(Lr | G | Le) + (L | 0.8W)
    4) 1.2D + 1.6W + 1.0L + 0.5(Lr | G | Le)
    5) 1.2D + 1.0E + 1.0L
    6) 0.9D + 1.6W + 1.6H
    7) 0.9D + 1.0E + 1.6H

AVISO DE INGENIERÍA: las constantes de abajo deben ser revisadas y firmadas por el ingeniero
responsable contra el texto oficial vigente (NSR-10 y sus decretos de actualización) antes de usar
el módulo para diseño. E está al nivel de resistencia según el Título A.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from typing import Dict, List, Sequence, Tuple

import numpy as np

from .solver import CaseResult, Solver, combine

ROLES = ("D", "F", "T", "L", "H", "Lr", "G", "Le", "W", "E")
_ROOF = ("Lr", "G", "Le")

Terms = Dict[str, float]  # rol -> factor


@dataclass(frozen=True)
class ComboDef:
    name: str
    terms: Terms


def nsr10_strength_combinations(l_reduced: bool = False) -> List[ComboDef]:
    """Definiciones simbólicas (rol -> factor). `l_reduced=True` aplica B.2.4.2.2 (L→0.5 en 3, 4 y 5);
    NO usar si hay estacionamientos, reunión pública o L0 > 4.8 kN/m²."""
    lf = 0.5 if l_reduced else 1.0
    out: List[ComboDef] = [ComboDef("B.2.4-1", {"D": 1.4, "F": 1.4})]
    for r in _ROOF:
        out.append(ComboDef(f"B.2.4-2[{r}]", {"D": 1.2, "F": 1.2, "T": 1.2, "L": 1.6, "H": 1.6, r: 0.5}))
    for r in _ROOF:
        out.append(ComboDef(f"B.2.4-3[{r},L]", {"D": 1.2, r: 1.6, "L": lf}))
        out.append(ComboDef(f"B.2.4-3[{r},W]", {"D": 1.2, r: 1.6, "W": 0.8}))
    for r in _ROOF:
        out.append(ComboDef(f"B.2.4-4[{r}]", {"D": 1.2, "W": 1.6, "L": lf, r: 0.5}))
    out.append(ComboDef("B.2.4-5", {"D": 1.2, "E": 1.0, "L": lf}))
    out.append(ComboDef("B.2.4-6", {"D": 0.9, "W": 1.6, "H": 1.6}))
    out.append(ComboDef("B.2.4-7", {"D": 0.9, "E": 1.0, "H": 1.6}))
    return out


def build_combinations(
    roles: Dict[str, Sequence[CaseResult]], defs: Sequence[ComboDef] | None = None, l_reduced: bool = False
) -> List[CaseResult]:
    """Instancia solo combinaciones cuyos roles requeridos tienen casos explícitos.

    `roles[rol]` es una lista de alternativas (p. ej. W: [viento +X, viento -X, viento +Y, viento -Y]);
    se genera una combinación por cada elección posible. Si falta un rol requerido, se omite la
    combinación completa; la ausencia nunca se interpreta como carga cero. Para declarar una acción
    inaplicable, el modelo debe aportar un caso explícito de cero y documentar esa decisión.
    """
    defs = list(defs) if defs is not None else nsr10_strength_combinations(l_reduced)
    unknown = set(roles) - set(ROLES)
    if unknown:
        raise ValueError(f"Roles desconocidos: {sorted(unknown)}")
    out: List[CaseResult] = []
    for d in defs:
        required = tuple(d.terms)
        if any(not roles.get(role) for role in required):
            continue
        for choice in product(*[roles[r] for r in required]):
            terms = [(d.terms[r], c) for r, c in zip(required, choice)]
            name = d.name + "(" + ",".join(f"{f:g}*{c.name}" for f, c in terms) + ")"
            out.append(combine(terms, name))
    # elimina duplicados (misma combinación generada por dos ramas sin casos de cubierta)
    seen, uniq = set(), []
    for r in out:
        parts = [
            np.round(r.u.ravel(), 12),
            np.round(r.reactions.ravel(), 12),
            np.round(r.applied_force, 12),
            np.round(r.applied_moment_o, 12),
        ]
        parts.extend(np.round(v.ravel(), 12) for v in r.end_forces.values())
        parts.extend(np.round(v.ravel(), 12) for v in r.q_local.values())
        key = tuple(v.tobytes() for v in parts)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
    return uniq


def envelope_member(solver: Solver, results: Sequence[CaseResult], member_id: str, n: int = 21) -> Dict[str, Dict[str, object]]:
    """Envolvente (máx/mín) de los esfuerzos de una barra con la combinación gobernante de cada valor."""
    comps = ("N", "Vy", "Vz", "T", "My", "Mz")
    best: Dict[str, Dict[str, object]] = {
        c: {"max": -np.inf, "max_combo": None, "min": np.inf, "min_combo": None} for c in comps
    }
    x = None
    for r in results:
        dgm = solver.member_diagram(r, member_id, n)
        x = dgm["x"]
        for c in comps:
            hi, lo = float(dgm[c].max()), float(dgm[c].min())
            if hi > best[c]["max"]:
                best[c]["max"], best[c]["max_combo"] = hi, r.name
            if lo < best[c]["min"]:
                best[c]["min"], best[c]["min_combo"] = lo, r.name
    return best
