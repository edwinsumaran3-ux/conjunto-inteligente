"""Propiedades mecánicas (kgf/cm2)."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Materiales:
    fc: float = 280.0           # f'c
    fy: float = 4200.0          # acero longitudinal
    Es: float = 2_000_000.0
    fyt: float | None = None    # acero transversal (None = fy)
    Ec: float | None = None     # None = 15000·√f'c (E.060 8.5.2)

    @property
    def ec(self) -> float:
        return self.Ec if self.Ec else 15000.0 * math.sqrt(self.fc)

    @property
    def fyh(self) -> float:
        return self.fyt if self.fyt else self.fy

    @property
    def beta1(self) -> float:
        if self.fc <= 280.0:
            return 0.85
        return max(0.65, 0.85 - 0.05 * (self.fc - 280.0) / 70.0)

    @property
    def eps_y(self) -> float:
        return self.fy / self.Es
