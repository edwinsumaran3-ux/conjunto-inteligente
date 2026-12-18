"""Solver de rigidez directa (matrices dispersas) para pórticos espaciales lineales.

Flujo: `Solver(model)` valida, ensambla K y la factoriza UNA vez; `solve_case()` resuelve cada caso
de carga elemental con la misma factorización; `combine()` superpone casos linealmente (combinaciones
de diseño). Análisis estrictamente lineal-elástico de primer orden.
"""
from __future__ import annotations

import warnings
import hashlib
import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from .elements import ElementCalc, build_element, equivalent_nodal_loads
from .model import LoadCase, Model, ModelError

DENSE_STABILITY_LIMIT = 1500  # GDL libres máximos para el análisis de modos de mecanismo (eigvalsh denso)
SOLVER_VERSION = "1.1.0"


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
    def __init__(
        self,
        model: Model,
        check_stability: bool = True,
        p_delta: bool = False,
        p_delta_max_iterations: int = 12,
        p_delta_tolerance: float = 1e-7,
    ):
        model.validate()
        self.model = model
        self.p_delta = bool(p_delta)
        if p_delta_max_iterations < 1:
            raise ModelError("p_delta_max_iterations debe ser >= 1")
        if not np.isfinite(p_delta_tolerance) or p_delta_tolerance <= 0:
            raise ModelError("p_delta_tolerance debe ser finita y > 0")
        self.p_delta_max_iterations = int(p_delta_max_iterations)
        self.p_delta_tolerance = float(p_delta_tolerance)
        self.solver_version = SOLVER_VERSION
        self.model_sha256 = self._model_sha256()
        self.p_delta_convergence: Dict[str, object] = {
            "enabled": self.p_delta,
            "converged": None,
            "iterations": 0,
            "tolerance": self.p_delta_tolerance,
        }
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
    def _model_sha256(self) -> str:
        payload = {
            "materials": {
                k: {"E": v.E, "nu": v.nu, "density": v.density}
                for k, v in self.model.materials.items()
            },
            "sections": {
                k: {"A": v.A, "Iy": v.Iy, "Iz": v.Iz, "J": v.J, "Avy": v.Avy, "Avz": v.Avz}
                for k, v in self.model.sections.items()
            },
            "nodes": {
                k: [v.x, v.y, v.z]
                for k, v in self.model.nodes.items()
            },
            "members": {
                k: {
                    "ni": v.ni,
                    "nj": v.nj,
                    "material": v.material,
                    "section": v.section,
                    "ref_vector": v.ref_vector,
                    "releases_i": v.releases_i,
                    "releases_j": v.releases_j,
                    "q_local": v.q_local,
                    "rigid_offset_i": v.rigid_offset_i,
                    "rigid_offset_j": v.rigid_offset_j,
                }
                for k, v in self.model.members.items()
            },
            "supports": [
                {"node": v.node, "fixed": list(v.fixed)}
                for v in self.model.supports
            ],
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def provenance(self) -> Dict[str, object]:
        return {
            "solver": "bim_structural",
            "solver_version": self.solver_version,
            "model_sha256": self.model_sha256,
            "analysis_type": (
                "P_DELTA_PRELIMINARY_LINEARIZED"
                if self.p_delta
                else "FIRST_ORDER_LINEAR_ELASTIC"
            ),
            "stability_checked": self.stability_checked,
            "p_delta": self.p_delta_convergence,
            "units": self.model.units,
        }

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
        scale = max(float(np.max(np.abs(w))), 1e-300)
        tol = max(1e-8 * scale, 1e-12)
        n_mech = int(np.sum(w < -tol))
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

    def mass_matrix(self) -> sp.csc_matrix:
        """Matriz de masa consistente por barra y transformada a ejes globales."""
        rows, cols, vals = [], [], []
        for e in self.elems.values():
            mat, sec = self.model.materials[e.member.material], self.model.sections[e.member.section]
            rhoA = mat.density * sec.A
            if rhoA <= 0:
                continue
            mloc = np.zeros((12, 12))
            L = e.L
            axial = rhoA * L / 6.0 * np.array([[2.0, 1.0], [1.0, 2.0]])
            mloc[np.ix_([0, 6], [0, 6])] = axial
            torsion_rho = mat.density * sec.J
            torsion = torsion_rho * L / 6.0 * np.array([[2.0, 1.0], [1.0, 2.0]])
            mloc[np.ix_([3, 9], [3, 9])] = torsion
            y = rhoA * L / 420.0 * np.array([
                [156.0, 22.0 * L, 54.0, -13.0 * L],
                [22.0 * L, 4.0 * L * L, 13.0 * L, -3.0 * L * L],
                [54.0, 13.0 * L, 156.0, -22.0 * L],
                [-13.0 * L, -3.0 * L * L, -22.0 * L, 4.0 * L * L],
            ])
            mloc[np.ix_([1, 5, 7, 11], [1, 5, 7, 11])] = y
            z = rhoA * L / 420.0 * np.array([
                [156.0, -22.0 * L, 54.0, 13.0 * L],
                [-22.0 * L, 4.0 * L * L, -13.0 * L, -3.0 * L * L],
                [54.0, -13.0 * L, 156.0, 22.0 * L],
                [13.0 * L, -3.0 * L * L, 22.0 * L, 4.0 * L * L],
            ])
            mloc[np.ix_([2, 4, 8, 10], [2, 4, 8, 10])] = z
            mglobal = e.T.T @ mloc @ e.T
            dofs = self._dofs(e.member.id)
            rows.append(np.repeat(dofs, 12))
            cols.append(np.tile(dofs, 12))
            vals.append(mglobal.ravel())
        if not rows:
            raise ModelError("No hay masa definida para el análisis modal")
        N = 6 * self.n
        M = sp.coo_matrix(
            (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
            shape=(N, N),
        ).tocsc()
        Mff = M[self.free][:, self.free]
        Mff = 0.5 * (Mff + Mff.T)
        positive = Mff.diagonal()
        if np.any(~np.isfinite(positive)) or np.any(positive <= 0):
            raise MechanismError("Matriz de masa inválida o singular")
        return Mff

    def modal_analysis(self, modes: int = 6) -> Dict[str, object]:
        if modes < 1:
            return {"frequencies_hz": [], "periods_s": [], "mode_count": 0}
        M = self.mass_matrix()
        n_modes = min(int(modes), max(1, self.free.size - 1))
        if n_modes < 1 or self.free.size < 2:
            return {"frequencies_hz": [], "periods_s": [], "mode_count": 0, "shapes": []}
        try:
            w2, vec = spla.eigsh(A=self._Kff, M=M, k=n_modes, sigma=0.0, which="LM")
        except (RuntimeError, ValueError) as exc:
            raise MechanismError(f"Análisis modal no convergió: {exc}") from exc
        order = np.argsort(w2)
        w2 = w2[order]
        vec = vec[:, order]
        w2 = np.real(w2)
        w2 = np.maximum(w2, 0.0)
        omega = np.sqrt(w2)
        frequencies = omega / (2.0 * np.pi)
        periods = np.divide(
            1.0,
            frequencies,
            out=np.zeros_like(frequencies),
            where=frequencies != 0,
        )
        shapes = np.zeros((n_modes, self.n, 6))
        for j in range(n_modes):
            full = np.zeros(6 * self.n)
            full[self.free] = vec[:, j]
            norm = np.linalg.norm(full[self.free])
            if norm:
                full /= norm
            shapes[j] = full.reshape(self.n, 6)
        return {
            "frequencies_hz": frequencies.tolist(),
            "periods_s": periods.tolist(),
            "mode_count": n_modes,
            "shapes": shapes.tolist(),
        }

    def _geometric_stiffness(self, e: ElementCalc, axial_force: float) -> np.ndarray:
        """Rigidez geométrica lineal preliminar de barra para efectos P-Δ."""
        if abs(axial_force) < np.finfo(float).eps:
            return np.zeros((12, 12))
        L = e.L
        n = axial_force
        kg = np.zeros((12, 12))
        block = n * np.array([
            [6/(5*L), 1/10, -6/(5*L), 1/10],
            [1/10, 2*L/15, -1/10, -L/30],
            [-6/(5*L), -1/10, 6/(5*L), -1/10],
            [1/10, -L/30, -1/10, 2*L/15],
        ])
        for inds in ([1, 5, 7, 11], [2, 4, 8, 10]):
            kg[np.ix_(inds, inds)] += block
        return kg

    def solve_case(self, case: LoadCase) -> CaseResult:
        N = 6 * self.n
        F = np.zeros(N)
        applied_f = np.zeros(3)
        applied_m = np.zeros(3)
        gravity = np.asarray(case.gravity, dtype=float)
        if gravity.shape != (3,) or not np.all(np.isfinite(gravity)):
            raise ModelError(f"Caso {case.name!r}: gravity debe tener 3 componentes finitas")
        for node, load in case.nodal.items():
            if node not in self._idx:
                raise ModelError(f"Caso {case.name!r}: nodo inexistente {node}")
            i = self._idx[node]
            v = np.asarray(load, dtype=float)
            if v.shape != (6,):
                raise ModelError(f"Caso {case.name!r}: la carga nodal en {node} debe tener 6 componentes")
            if not np.all(np.isfinite(v)):
                raise ModelError(f"Caso {case.name!r}: carga nodal en {node} contiene valores no finitos")
            F[6 * i : 6 * i + 6] += v
            applied_f += v[:3]
            applied_m += np.cross(self.model.nodes[node].xyz, v[:3]) + v[3:]
        for mid, load in case.member_global_q.items():
            if mid not in self.model.members:
                raise ModelError(f"Caso {case.name!r}: barra inexistente {mid}")
            q = np.asarray(load, dtype=float)
            if q.shape != (3,) or not np.all(np.isfinite(q)):
                raise ModelError(f"Caso {case.name!r}: carga global en {mid} debe tener 3 componentes finitas")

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
        K_for_residual = self.K
        if self.p_delta:
            relative_change = float("inf")
            force_residual = float("inf")
            energy_residual = float("inf")
            converged = False
            for iteration in range(1, self.p_delta_max_iterations + 1):
                u_old = u[self.free].copy()
                rows, cols, vals = [], [], []
                for mid, e in self.elems.items():
                    dloc = e.T @ u[self._dofs(mid)]
                    end = e.end_forces(dloc, fe_full[mid])
                    kg = self._geometric_stiffness(e, -float(end[0]))
                    # e.k_eff está en locales; Kg se transforma a globales aquí.
                    kg_global = e.T.T @ kg @ e.T
                    dofs = self._dofs(mid)
                    k_total = kg_global + e.k_global
                    rows.append(np.repeat(dofs, 12))
                    cols.append(np.tile(dofs, 12))
                    vals.append(k_total.ravel())
                Ktg = sp.coo_matrix(
                    (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                    shape=(N, N),
                ).tocsr()
                K_for_residual = Ktg
                Kffg = Ktg[self.free][:, self.free].tocsc()
                try:
                    lu_g = spla.splu(Kffg)
                except RuntimeError as exc:
                    raise MechanismError(f"Estabilidad P-Δ no convergente/matriz singular: {exc}") from exc
                u[self.free] = lu_g.solve(F[self.free])
                scale = max(float(np.linalg.norm(u[self.free])), 1e-300)
                relative_change = float(np.linalg.norm(u[self.free] - u_old)) / scale
                force_residual = float(
                    np.linalg.norm(Kffg @ u[self.free] - F[self.free])
                )
                force_scale = max(float(np.linalg.norm(F[self.free])), 1e-300)
                force_residual /= force_scale
                delta_u = u[self.free] - u_old
                energy_residual = abs(float(delta_u @ (Kffg @ u[self.free] - F[self.free])))
                energy_scale = max(
                    abs(float(u[self.free] @ F[self.free])) ,
                    float(delta_u @ (Kffg @ delta_u)),
                    1e-300,
                )
                energy_residual /= energy_scale
                self.p_delta_convergence["iterations"] = iteration
                self.p_delta_convergence["relative_change"] = relative_change
                self.p_delta_convergence["force_residual"] = force_residual
                self.p_delta_convergence["energy_residual"] = energy_residual
                if (
                    relative_change < self.p_delta_tolerance
                    and force_residual < self.p_delta_tolerance
                    and energy_residual < self.p_delta_tolerance
                ):
                    converged = True
                    break
            self.p_delta_convergence["converged"] = converged
            if not converged:
                raise MechanismError(
                    "P-Δ no convergió: "
                    f"{self.p_delta_max_iterations} iteraciones, cambio relativo "
                    f"{relative_change:.3e}, residuo de fuerza "
                    f"{force_residual:.3e}, residuo de energía "
                    f"{energy_residual:.3e}, tolerancia "
                    f"{self.p_delta_tolerance:.3e}"
                )
        else:
            self.p_delta_convergence["converged"] = True
        # residuo: detecta mecanismos que la factorización no marcó como singulares
        if self.p_delta:
            res = K_for_residual[self.free][:, self.free] @ u[self.free] - F[self.free]
        else:
            res = self._Kff @ u[self.free] - F[self.free]
        denom = max(np.linalg.norm(F[self.free]), 1e-300)
        if np.linalg.norm(res) / denom > 1e-6:
            raise MechanismError("Residuo elevado en la solución: estructura mal condicionada o inestable")

        reac = K_for_residual @ u - F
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
        if member_id not in self.elems:
            raise ModelError(f"Barra inexistente {member_id}")
        if isinstance(n, bool) or not isinstance(n, (int, np.integer)) or n < 2:
            raise ModelError("Se requieren al menos 2 estaciones para el diagrama")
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
