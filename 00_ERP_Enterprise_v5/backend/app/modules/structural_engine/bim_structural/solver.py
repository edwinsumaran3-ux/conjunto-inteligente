"""Solver de rigidez directa (matrices dispersas) para pórticos espaciales lineales.

Flujo: `Solver(model)` valida, ensambla K y la factoriza UNA vez; `solve_case()` resuelve cada caso
de carga elemental con la misma factorización; `combine()` superpone casos linealmente (combinaciones
de diseño). Análisis estrictamente lineal-elástico de primer orden.
"""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from .elements import ElementCalc, build_element, equivalent_nodal_loads
from .model import LoadCase, Model, ModelError

DENSE_STABILITY_LIMIT = 1500  # GDL libres máximos para el análisis de modos de mecanismo (eigvalsh denso)


class MechanismError(ModelError):
    """La estructura es inestable (mecanismo o apoyos insuficientes)."""


@dataclass
class CaseResult:
    """Resultados lineales: pueden escalarse y sumarse (superposición)."""

    name: str
    node_ids: List[str]
    u: np.ndarray  # (n, 6) desplazamientos globales
    reactions: np.ndarray  # (n, 6) reacciones globales (0 en nodos libres)
    end_forces: Dict[str, np.ndarray]  # barra -> (12,) fuerzas de extremo, ejes locales
    q_local: Dict[str, np.ndarray]  # barra -> (3,) carga distribuida local total
    applied_force: np.ndarray  # (3,) resultante de cargas aplicadas (global)
    applied_moment_o: np.ndarray  # (3,) momento resultante de las cargas aplicadas respecto al origen

    def scaled(self, f: float, name: Optional[str] = None) -> "CaseResult":
        return CaseResult(
            name or f"{f:g}*{self.name}",
            self.node_ids,
            f * self.u,
            f * self.reactions,
            {k: f * v for k, v in self.end_forces.items()},
            {k: f * v for k, v in self.q_local.items()},
            f * self.applied_force,
            f * self.applied_moment_o,
        )

    def __add__(self, o: "CaseResult") -> "CaseResult":
        return CaseResult(
            f"{self.name}+{o.name}",
            self.node_ids,
            self.u + o.u,
            self.reactions + o.reactions,
            {k: self.end_forces[k] + o.end_forces[k] for k in self.end_forces},
            {k: self.q_local[k] + o.q_local[k] for k in self.q_local},
            self.applied_force + o.applied_force,
            self.applied_moment_o + o.applied_moment_o,
        )

    def displacement(self, node: str) -> np.ndarray:
        return self.u[self.node_ids.index(node)]

    def reaction(self, node: str) -> np.ndarray:
        return self.reactions[self.node_ids.index(node)]


def combine(terms: Sequence[Tuple[float, CaseResult]], name: str = "combo") -> CaseResult:
    if not terms:
        raise ValueError("Combinación vacía")
    f0, r0 = terms[0]
    out = r0.scaled(f0)
    for f, r in terms[1:]:
        out = out + r.scaled(f)
    out.name = name
    return out


class Solver:
    def __init__(self, model: Model, check_stability: bool = True):
        model.validate()
        self.model = model
        self.node_ids: List[str] = list(model.nodes)
        self._idx = {n: i for i, n in enumerate(self.node_ids)}
        self.n = len(self.node_ids)
        self.elems: Dict[str, ElementCalc] = {mid: build_element(model, m) for mid, m in model.members.items()}

        fixed = np.zeros(6 * self.n, dtype=bool)
        for s in model.supports:
            i = self._idx[s.node]
            fixed[6 * i : 6 * i + 6] = np.asarray(s.fixed, dtype=bool)
        self.fixed = fixed
        self.free = np.flatnonzero(~fixed)
        if self.free.size == 0:
            raise ModelError("Todos los GDL están restringidos")

        self.K = self._assemble()
        Kff = self.K[self.free][:, self.free].tocsc()
        self.stability_checked = False
        if check_stability:
            self._check_mechanisms(Kff)
        try:
            self._lu = spla.splu(Kff)
        except RuntimeError as exc:  # matriz exactamente singular
            raise MechanismError(f"Matriz de rigidez singular: {exc}") from exc
        self._Kff = Kff

    # ------------------------------------------------------------------
    def _dofs(self, member_id: str) -> np.ndarray:
        m = self.model.members[member_id]
        i, j = self._idx[m.ni], self._idx[m.nj]
        return np.r_[np.arange(6 * i, 6 * i + 6), np.arange(6 * j, 6 * j + 6)]

    def _assemble(self) -> sp.csr_matrix:
        rows, cols, vals = [], [], []
        for mid, e in self.elems.items():
            dofs = self._dofs(mid)
            kg = e.k_global
            rows.append(np.repeat(dofs, 12))
            cols.append(np.tile(dofs, 12))
            vals.append(kg.ravel())
        N = 6 * self.n
        K = sp.coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(N, N))
        return K.tocsr()

    def _check_mechanisms(self, Kff: sp.csc_matrix) -> None:
        nfree = Kff.shape[0]
        if nfree > DENSE_STABILITY_LIMIT:
            warnings.warn(
                f"Análisis de estabilidad omitido ({nfree} GDL > {DENSE_STABILITY_LIMIT}); "
                "se confía en la detección por residuo.",
                RuntimeWarning,
            )
            return
        w = np.linalg.eigvalsh(Kff.toarray())
        scale = float(w.max())
        n_mech = int(np.sum(w < 1e-10 * scale))
        self.stability_checked = True
        if n_mech:
            raise MechanismError(
                f"Estructura inestable: {n_mech} modo(s) de mecanismo (apoyos insuficientes, "
                "nodos con liberaciones que dejan GDL sin rigidez, o conexiones articuladas inestables)."
            )

    # ------------------------------------------------------------------
    def _member_q_local(self, mid: str, case: LoadCase) -> np.ndarray:
        e = self.elems[mid]
        m = e.member
        q = np.array(m.q_local, dtype=float)
        qg = np.zeros(3)
        if mid in case.member_global_q:
            qg = qg + np.asarray(case.member_global_q[mid], dtype=float)
        if case.self_weight:
            mat, sec = self.model.materials[m.material], self.model.sections[m.section]
            qg = qg + mat.density * sec.A * np.asarray(case.gravity, dtype=float)
        return q + e.R @ qg

    def solve_case(self, case: LoadCase) -> CaseResult:
        N = 6 * self.n
        F = np.zeros(N)
        applied_f = np.zeros(3)
        applied_m = np.zeros(3)
        for node, load in case.nodal.items():
            if node not in self._idx:
                raise ModelError(f"Caso {case.name!r}: nodo inexistente {node}")
            i = self._idx[node]
            v = np.asarray(load, dtype=float)
            if v.shape != (6,):
                raise ModelError(f"Caso {case.name!r}: la carga nodal en {node} debe tener 6 componentes")
            F[6 * i : 6 * i + 6] += v
            applied_f += v[:3]
            applied_m += np.cross(self.model.nodes[node].xyz, v[:3]) + v[3:]
        for mid in case.member_global_q:
            if mid not in self.model.members:
                raise ModelError(f"Caso {case.name!r}: barra inexistente {mid}")

        q_loc: Dict[str, np.ndarray] = {}
        fe_full: Dict[str, np.ndarray] = {}
        for mid, e in self.elems.items():
            q = self._member_q_local(mid, case)
            q_loc[mid] = q
            fe = equivalent_nodal_loads(q, e.L)
            fe_full[mid] = fe
            if np.any(q):
                F[self._dofs(mid)] += e.T.T @ e.fe_eff(fe)
                # resultante: q actúa en el punto medio
                qg = e.R.T @ q
                mp = 0.5 * (self.model.nodes[e.member.ni].xyz + self.model.nodes[e.member.nj].xyz)
                applied_f += qg * e.L
                applied_m += np.cross(mp, qg * e.L)

        u = np.zeros(N)
        u[self.free] = self._lu.solve(F[self.free])
        # residuo: detecta mecanismos que la factorización no marcó como singulares
        res = self._Kff @ u[self.free] - F[self.free]
        denom = max(np.linalg.norm(F[self.free]), 1e-300)
        if np.linalg.norm(res) / denom > 1e-6:
            raise MechanismError("Residuo elevado en la solución: estructura mal condicionada o inestable")

        reac = self.K @ u - F
        reac[self.free] = 0.0

        end_forces: Dict[str, np.ndarray] = {}
        for mid, e in self.elems.items():
            d_loc = e.T @ u[self._dofs(mid)]
            end_forces[mid] = e.end_forces(d_loc, fe_full[mid])

        return CaseResult(
            case.name,
            self.node_ids,
            u.reshape(self.n, 6),
            reac.reshape(self.n, 6),
            end_forces,
            q_loc,
            applied_f,
            applied_m,
        )

    # ------------------------------------------------------------------
    def equilibrium_residual(self, r: CaseResult) -> Dict[str, float]:
        """Equilibrio global: Σ(reacciones + cargas aplicadas) = 0 en fuerzas y momentos (respecto al origen)."""
        Rf = np.zeros(3)
        Rm = np.zeros(3)
        for k, nid in enumerate(self.node_ids):
            f, m = r.reactions[k, :3], r.reactions[k, 3:]
            Rf += f
            Rm += np.cross(self.model.nodes[nid].xyz, f) + m
        ef = float(np.linalg.norm(Rf + r.applied_force))
        em = float(np.linalg.norm(Rm + r.applied_moment_o))
        sf = max(float(np.linalg.norm(r.applied_force)), float(np.abs(r.reactions[:, :3]).max()), 1e-300)
        sm = max(float(np.linalg.norm(r.applied_moment_o)), 1e-300)
        return {"force_abs": ef, "force_rel": ef / sf, "moment_abs": em, "moment_rel": em / sm}

    def member_diagram(self, r: CaseResult, member_id: str, n: int = 21) -> Dict[str, np.ndarray]:
        """Diagramas de esfuerzos internos a lo largo de la barra (n estaciones).

        Convención: esfuerzo sobre la cara +x del tramo izquierdo, en ejes locales.
        N>0 tracción; Vy, Vz cortantes; T torsión; My, Mz momentos (Mz>0 = tracción en la fibra -y... ver docs).
        Para una viga horizontal con gravedad en -z, el momento positivo de flexión (tracción abajo) es My<0.
        """
        e = self.elems[member_id]
        f = r.end_forces[member_id][:6]
        qx, qy, qz = r.q_local[member_id]
        x = np.linspace(0.0, e.L, n)
        return {
            "x": x,
            "N": -(f[0] + qx * x),
            "Vy": -(f[1] + qy * x),
            "Vz": -(f[2] + qz * x),
            "T": np.full_like(x, -f[3]),
            "My": -(f[4] + x * f[2] + qz * x**2 / 2),
            "Mz": -f[5] + x * f[1] + qy * x**2 / 2,
        }
