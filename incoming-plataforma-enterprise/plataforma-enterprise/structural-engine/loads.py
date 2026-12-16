"""Cargas y combinaciones — normativa ACI 318 / AISC 360 / NSR-10."""
from enum import Enum
from pydantic import BaseModel

class LoadType(str, Enum):
    DEAD="D"; LIVE="L"; SNOW="S"; WIND="W"; SEISMIC="E"

class LoadCase(BaseModel):
    name: str
    type: LoadType
    value_kN: float

# ACI 318-19 §5.3 / NSR-10 B.2.3
STRENGTH_COMBINATIONS = [
    ("1.4D", {"D": 1.4}),
    ("1.2D+1.6L", {"D": 1.2, "L": 1.6}),
    ("1.2D+1.6L+0.5S", {"D": 1.2, "L": 1.6, "S": 0.5}),
    ("1.2D+1.0W+1.0L+0.5S", {"D": 1.2, "W": 1.0, "L": 1.0, "S": 0.5}),
    ("1.2D+1.0E+1.0L", {"D": 1.2, "E": 1.0, "L": 1.0}),
    ("0.9D+1.0W", {"D": 0.9, "W": 1.0}),
    ("0.9D+1.0E", {"D": 0.9, "E": 1.0}),
]

def factored_load(cases: list[LoadCase]) -> list[tuple[str, float]]:
    """Devuelve (nombre_combinación, carga factorada kN) para cada combinación."""
    by_type: dict[str, float] = {}
    for c in cases:
        by_type[c.type.value] = by_type.get(c.type.value, 0.0) + c.value_kN
    return [(name, sum(coef * by_type.get(t, 0.0) for t, coef in combo.items()))
            for name, combo in STRENGTH_COMBINATIONS]
