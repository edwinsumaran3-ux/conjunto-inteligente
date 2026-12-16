"""Load combinations per ASCE 7-22 §2.3 (strength) and §2.4 (service)."""
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class LoadSet:
    D: float   # kPa dead
    L: float   # kPa live
    Lr: float  # kPa roof live
    S: float = 0.0
    W: float = 0.0
    E: float = 0.0


def strength_combinations(ls: LoadSet) -> dict[str, float]:
    """ASCE 7-22 §2.3 basic combos → factored uniform pressure w_u (kPa)."""
    D, L, Lr, S = ls.D, ls.L, ls.Lr, ls.S
    combos = {
        "1.4D": 1.4 * D,
        "1.2D+1.6L+0.5(Lr or S)": 1.2 * D + 1.6 * L + 0.5 * max(Lr, S),
        "1.2D+1.6(Lr or S)+(1.0L)": 1.2 * D + 1.6 * max(Lr, S) + 1.0 * L,
        "1.2D+1.0W+0.5L+0.5(Lr or S)": 1.2 * D + 0.5 * L + 0.5 * max(Lr, S),
        "1.2D+1.0E+1.0L+0.2S": 1.2 * D + 1.0 * L + 0.2 * S,
        "0.9D+1.0W": 0.9 * D,
        "0.9D+1.0E": 0.9 * D,
    }
    return combos


def governing_wu(ls: LoadSet) -> tuple[str, float]:
    combos = strength_combinations(ls)
    name = max(combos, key=combos.get)
    return name, combos[name]


def service_pressure(ls: LoadSet) -> float:
    """ASCE 7-22 §2.4: D + L (for footing sizing)."""
    return ls.D + ls.L
