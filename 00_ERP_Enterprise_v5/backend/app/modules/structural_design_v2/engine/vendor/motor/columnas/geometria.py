"""Utilidades geométricas de polígonos (coordenadas en cm)."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


def _siguiente(v: np.ndarray) -> np.ndarray:
    """El vértice siguiente de cada uno (= np.roll(v, -1), sin su costo fijo)."""
    return np.concatenate((v[1:], v[:1]))


def area_centroide(p: np.ndarray) -> tuple[float, float, float]:
    """Área con signo (CCW > 0) y centroide de un polígono (n, 2)."""
    x, y = p[:, 0], p[:, 1]
    xs, ys = _siguiente(x), _siguiente(y)
    cr = x * ys - xs * y
    a2 = cr.sum()
    if abs(a2) < 1e-12:
        return 0.0, 0.0, 0.0
    cx = ((x + xs) * cr).sum() / (3.0 * a2)
    cy = ((y + ys) * cr).sum() / (3.0 * a2)
    return a2 / 2.0, cx, cy


def inercias(p: np.ndarray) -> tuple[float, float, float]:
    """Ix, Iy, Ixy centroidales de un polígono CCW."""
    a, cx, cy = area_centroide(p)
    x, y = p[:, 0] - cx, p[:, 1] - cy
    xs, ys = _siguiente(x), _siguiente(y)
    cr = x * ys - xs * y
    ix = ((y * y + y * ys + ys * ys) * cr).sum() / 12.0
    iy = ((x * x + x * xs + xs * xs) * cr).sum() / 12.0
    ixy = ((x * ys + 2 * x * y + 2 * xs * ys + xs * y) * cr).sum() / 24.0
    s = 1.0 if a >= 0 else -1.0
    return s * ix, s * iy, s * ixy


def recortar(p: np.ndarray, u: np.ndarray, limite: float) -> np.ndarray:
    """Parte del polígono con u·p >= limite (Sutherland-Hodgman, un semiplano)."""
    v = p @ u - limite
    n = len(p)
    out = []
    for i in range(n):
        j = (i + 1) % n
        if v[i] >= 0:
            out.append(p[i])
        if (v[i] >= 0) != (v[j] >= 0):
            t = v[i] / (v[i] - v[j])
            out.append(p[i] + t * (p[j] - p[i]))
    return np.array(out) if out else np.empty((0, 2))


def rotar(p: np.ndarray, grados: float) -> np.ndarray:
    if not grados:
        return p.copy()
    t = math.radians(grados)
    c, s = round(math.cos(t), 12), round(math.sin(t), 12)
    r = np.array([[c, -s], [s, c]])
    return p @ r.T


def reparto(a: float, b: float, n: int) -> list[float]:
    """n valores equiespaciados estrictamente entre a y b."""
    return [a + (b - a) * (k + 1) / (n + 1) for k in range(n)]


@dataclass
class Rect:
    """Rectángulo alineado a ejes (xmin, ymin, xmax, ymax)."""
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def ancho(self) -> float:      # dimensión en X
        return self.x1 - self.x0

    @property
    def alto(self) -> float:       # dimensión en Y
        return self.y1 - self.y0

    @property
    def area(self) -> float:
        return self.ancho * self.alto

    def rotado(self, grados: float) -> "Rect":
        q = rotar(np.array([[self.x0, self.y0], [self.x1, self.y1]]), grados)
        return Rect(q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max())

    def contiene(self, x: float, y: float, tol: float = 1e-6) -> bool:
        return self.x0 - tol <= x <= self.x1 + tol and self.y0 - tol <= y <= self.y1 + tol

    def solape(self, o: "Rect") -> float:
        w = min(self.x1, o.x1) - max(self.x0, o.x0)
        h = min(self.y1, o.y1) - max(self.y0, o.y0)
        return max(w, 0.0) * max(h, 0.0)

    def poligono(self) -> np.ndarray:
        return np.array([[self.x0, self.y0], [self.x1, self.y0], [self.x1, self.y1], [self.x0, self.y1]])
