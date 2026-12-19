"""Elemento barra 3D de Euler-Bernoulli (12 GDL) con liberaciones de extremo por condensación estática.

Convenciones
------------
* Ejes locales: x a lo largo de la barra (i -> j); y, z perpendiculares (terna derecha, z = ref_vector proyectado).
* GDL locales por extremo: u, v, w, θx, θy, θz. Orden del elemento: [i(6), j(6)].
* Flexión en el plano x-y usa Iz y (v, θz); flexión en el plano x-z usa Iy y (w, θy), con θy = -dw/dx.
* `f = k d - fe` son las fuerzas que los nudos ejercen sobre la barra en sus extremos (ejes locales).

Incluye una formulación Timoshenko opcional por áreas Avy/Avz. Los efectos P-Δ, alabeo y
geometría no lineal deben habilitarse y validar explícitamente fuera de esta matriz lineal.
Para vigas con luz/canto < ~5 (vigas de gran canto, muros) los desplazamientos están subestimados.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np

from .model import Member, Model, ModelError

_REL_INDEX = {"rx": 3, "ry": 4, "rz": 5}


def local_axes(
    pi: np.ndarray, pj: np.ndarray, ref: Optional[Tuple[float, float, float]] = None
) -> Tuple[np.ndarray, float]:
    """Devuelve la matriz de rotación R (3x3, filas = ex, ey, ez) y la longitud L."""
    d = pj - pi
    L = float(np.linalg.norm(d))
    ex = d / L
    if ref is None:
        r = np.array([0.0, 0.0, 1.0])
        if abs(float(ex @ r)) > 0.999:  # barra (casi) vertical
            r = np.array([0.0, 1.0, 0.0])
    else:
        r = np.asarray(ref, dtype=float)
    ez = r - (r @ ex) * ex
    nz = np.linalg.norm(ez)
    if nz < 1e-9:
        raise ModelError("ref_vector paralelo al eje de la barra")
    ez /= nz
    ey = np.cross(ez, ex)
    return np.vstack([ex, ey, ez]), L


def k_local(
    E: float,
    G: float,
    A: float,
    Iy: float,
    Iz: float,
    J: float,
    L: float,
    Avy: Optional[float] = None,
    Avz: Optional[float] = None,
) -> np.ndarray:
    k = np.zeros((12, 12))
    a, t = E * A / L, G * J / L
    k[0, 0] = k[6, 6] = a
    k[0, 6] = -a
    k[3, 3] = k[9, 9] = t
    k[3, 9] = -t
    # plano x-y (v, θz) con Iz
    phi_y = 12 * E * Iz / (G * (Avy if Avy is not None else float("inf")) * L**2)
    if Avy is None:
        phi_y = 0.0
    den_y = 1.0 + phi_y
    c1 = 12 * E * Iz / (L**3 * den_y)
    c2 = 6 * E * Iz / (L**2 * den_y)
    c3 = (4.0 + phi_y) * E * Iz / (L * den_y)
    c4 = (2.0 - phi_y) * E * Iz / (L * den_y)
    k[1, 1] = k[7, 7] = c1
    k[1, 7] = -c1
    k[1, 5] = k[1, 11] = c2
    k[5, 7] = k[7, 11] = -c2
    k[5, 5] = k[11, 11] = c3
    k[5, 11] = c4
    # plano x-z (w, θy) con Iy (θy = -dw/dx -> cambian signos de los acoplamientos)
    phi_z = 12 * E * Iy / (G * (Avz if Avz is not None else float("inf")) * L**2)
    if Avz is None:
        phi_z = 0.0
    den_z = 1.0 + phi_z
    d1 = 12 * E * Iy / (L**3 * den_z)
    d2 = 6 * E * Iy / (L**2 * den_z)
    d3 = (4.0 + phi_z) * E * Iy / (L * den_z)
    d4 = (2.0 - phi_z) * E * Iy / (L * den_z)
    k[2, 2] = k[8, 8] = d1
    k[2, 8] = -d1
    k[2, 4] = k[2, 10] = -d2
    k[4, 8] = k[8, 10] = d2
    k[4, 4] = k[10, 10] = d3
    k[4, 10] = d4
    return k + np.triu(k, 1).T  # solo se llenó el triángulo superior


def equivalent_nodal_loads(q: np.ndarray, L: float) -> np.ndarray:
    """Cargas nodales equivalentes (ejes locales) de una carga uniforme q=(qx,qy,qz) [fuerza/longitud]."""
    qx, qy, qz = (float(v) for v in q)
    fe = np.zeros(12)
    fe[0] = fe[6] = qx * L / 2
    fe[1] = fe[7] = qy * L / 2
    fe[5], fe[11] = qy * L**2 / 12, -qy * L**2 / 12
    fe[2] = fe[8] = qz * L / 2
    fe[4], fe[10] = -qz * L**2 / 12, qz * L**2 / 12
    return fe


def block_rotation(R: np.ndarray) -> np.ndarray:
    T = np.zeros((12, 12))
    for i in range(4):
        T[3 * i : 3 * i + 3, 3 * i : 3 * i + 3] = R
    return T


@dataclass
class ElementCalc:
    member: Member
    L: float
    R: np.ndarray  # 3x3 global -> local
    T: np.ndarray  # 12x12
    k_full: np.ndarray  # local, sin condensar
    k_eff: np.ndarray  # local, condensada (filas/cols liberadas = 0)
    ret: np.ndarray  # índices retenidos
    rel: np.ndarray  # índices liberados
    _kcc_inv_kcr: Optional[np.ndarray]
    _krc_kcc_inv: Optional[np.ndarray]
    _kcc_inv: Optional[np.ndarray]

    @property
    def k_global(self) -> np.ndarray:
        return self.T.T @ self.k_eff @ self.T

    def fe_eff(self, fe: np.ndarray) -> np.ndarray:
        """Cargas equivalentes locales ya condensadas."""
        if self.rel.size == 0:
            return fe
        out = np.zeros(12)
        out[self.ret] = fe[self.ret] - self._krc_kcc_inv @ fe[self.rel]
        return out

    def end_forces(self, d_local: np.ndarray, fe: np.ndarray) -> np.ndarray:
        """Fuerzas de extremo (ejes locales) recuperando los GDL liberados: f = k d - fe."""
        d = d_local.copy()
        if self.rel.size:
            d[self.rel] = self._kcc_inv @ (fe[self.rel] - self.k_full[np.ix_(self.rel, self.ret)] @ d[self.ret])
        f = self.k_full @ d - fe
        if self.rel.size:
            f[self.rel] = 0.0  # liberadas: cero por construcción (se elimina ruido numérico)
        return f


def build_element(model: Model, member: Member) -> ElementCalc:
    if np.any(np.asarray(member.rigid_offset_i, dtype=float) != 0.0) or np.any(
        np.asarray(member.rigid_offset_j, dtype=float) != 0.0
    ):
        raise ModelError(
            f"Barra {member.id}: rígidos de extremo no implementados; use offsets iguales a cero"
        )
    ni, nj = model.nodes[member.ni], model.nodes[member.nj]
    mat, sec = model.materials[member.material], model.sections[member.section]
    R, L = local_axes(ni.xyz, nj.xyz, member.ref_vector)
    T = block_rotation(R)
    kf = k_local(mat.E, mat.G, sec.A, sec.Iy, sec.Iz, sec.J, L, sec.Avy, sec.Avz)
    rel = np.array(
        sorted([_REL_INDEX[r] for r in member.releases_i] + [6 + _REL_INDEX[r] for r in member.releases_j]),
        dtype=int,
    )
    if len(set(rel.tolist())) != rel.size:
        raise ModelError(f"Barra {member.id}: liberaciones duplicadas")
    ret = np.setdiff1d(np.arange(12), rel)
    if rel.size == 0:
        return ElementCalc(member, L, R, T, kf, kf, ret, rel, None, None, None)
    kcc = kf[np.ix_(rel, rel)]
    if np.linalg.cond(kcc) > 1e12:
        raise ModelError(
            f"Barra {member.id}: las liberaciones dejan un modo de cuerpo rígido interno (p. ej. torsión liberada en ambos extremos)"
        )
    kcc_inv = np.linalg.inv(kcc)
    krc = kf[np.ix_(ret, rel)]
    kcr = kf[np.ix_(rel, ret)]
    ke = np.zeros((12, 12))
    ke[np.ix_(ret, ret)] = kf[np.ix_(ret, ret)] - krc @ kcc_inv @ kcr
    ke = 0.5 * (ke + ke.T)
    return ElementCalc(member, L, R, T, kf, ke, ret, rel, kcc_inv @ kcr, krc @ kcc_inv, kcc_inv)
