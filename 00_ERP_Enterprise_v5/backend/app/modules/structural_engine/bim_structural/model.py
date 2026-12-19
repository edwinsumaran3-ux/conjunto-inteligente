"""Modelo de datos del motor estructural (pórtico espacial 3D).

Unidades: el motor es agnóstico, pero TODO el modelo debe usar un sistema coherente.
Recomendado SI: m, N, Pa (N/m²), N·m. Un modelo mezclado (kN con m y MPa) da resultados
silenciosamente erróneos, por eso las unidades viven en el modelo y se devuelven en los resultados.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

# Orden de los 6 grados de libertad por nodo: ux, uy, uz, rx, ry, rz
DOF_NAMES = ("ux", "uy", "uz", "rx", "ry", "rz")


class ModelError(ValueError):
    """Error de validación del modelo (entrada inválida o mecanismo)."""


@dataclass(frozen=True)
class Material:
    name: str
    E: float  # módulo de elasticidad
    nu: float  # Poisson
    density: float = 0.0  # masa por volumen (para peso propio)

    def __post_init__(self) -> None:
        if not np.all(np.isfinite([self.E, self.nu, self.density])):
            raise ModelError(f"Material {self.name!r}: E, nu y densidad deben ser finitos")
        if self.E <= 0:
            raise ModelError(f"Material {self.name!r}: E debe ser > 0")
        if not (-1.0 < self.nu < 0.5):
            raise ModelError(f"Material {self.name!r}: nu fuera de rango (-1, 0.5)")
        if self.density < 0:
            raise ModelError(f"Material {self.name!r}: densidad negativa")

    @property
    def G(self) -> float:
        return self.E / (2.0 * (1.0 + self.nu))


@dataclass(frozen=True)
class Section:
    name: str
    A: float  # área axial
    Iy: float  # inercia respecto al eje local y (flexión en plano x-z)
    Iz: float  # inercia respecto al eje local z (flexión en plano x-y)
    J: float  # constante torsional de St. Venant
    Avy: Optional[float] = None  # área efectiva a cortante en plano local x-y
    Avz: Optional[float] = None  # área efectiva a cortante en plano local x-z

    def __post_init__(self) -> None:
        if not np.all(np.isfinite([self.A, self.Iy, self.Iz, self.J])):
            raise ModelError(f"Sección {self.name!r}: las propiedades deben ser finitas")
        for k in ("A", "Iy", "Iz", "J"):
            if getattr(self, k) <= 0:
                raise ModelError(f"Sección {self.name!r}: {k} debe ser > 0")
        for k in ("Avy", "Avz"):
            value = getattr(self, k)
            if value is not None:
                if not np.isfinite(value) or value <= 0:
                    raise ModelError(f"Sección {self.name!r}: {k} debe ser > 0")

    @staticmethod
    def rectangular(name: str, b: float, h: float) -> "Section":
        """Rectángulo b (ancho, dirección local y) x h (alto, dirección local z).

        Iy = b h³/12 (flexión fuerte si h > b, plano x-z); Iz = h b³/12.
        J por la aproximación de Roark: J = a b³ [1/3 - 0.21 (b/a)(1 - b⁴/(12 a⁴))], a >= b.
        """
        if b <= 0 or h <= 0:
            raise ModelError("Dimensiones de la sección rectangular deben ser > 0")
        a, c = (h, b) if h >= b else (b, h)
        J = a * c**3 * (1.0 / 3.0 - 0.21 * (c / a) * (1.0 - c**4 / (12.0 * a**4)))
        return Section(name, A=b * h, Iy=b * h**3 / 12.0, Iz=h * b**3 / 12.0, J=J)

    @staticmethod
    def circular(name: str, d: float) -> "Section":
        if d <= 0:
            raise ModelError("Diámetro debe ser > 0")
        I = np.pi * d**4 / 64.0
        return Section(name, A=np.pi * d**2 / 4.0, Iy=I, Iz=I, J=2.0 * I)


@dataclass
class Node:
    id: str
    x: float
    y: float
    z: float

    @property
    def xyz(self) -> np.ndarray:
        return np.array([self.x, self.y, self.z], dtype=float)


@dataclass
class Member:
    """Barra prismática. `releases` usa nombres de DOF local en cada extremo.

    Ejemplo articulación en el extremo j para flexión alrededor de z: releases_j=("rz",).
    Se permiten: rx (torsión), ry, rz. Liberar traslaciones no está soportado (mecanismos).
    """

    id: str
    ni: str
    nj: str
    material: str
    section: str
    # Vector que define el plano local x-z (eje local z queda en el semiplano de este vector).
    # Por defecto: eje global Z (vertical); si la barra es vertical, eje global Y.
    ref_vector: Optional[Tuple[float, float, float]] = None
    releases_i: Tuple[str, ...] = ()
    releases_j: Tuple[str, ...] = ()
    # Carga distribuida uniforme en ejes LOCALES (fuerza/longitud): (qx, qy, qz)
    q_local: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    # Rígidos desde los nudos hacia el inicio/fin real de la barra (ejes locales).
    rigid_offset_i: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    rigid_offset_j: Tuple[float, float, float] = (0.0, 0.0, 0.0)


@dataclass
class Support:
    """Restricciones por nodo: tupla de 6 booleanos (True = restringido)."""

    node: str
    fixed: Tuple[bool, bool, bool, bool, bool, bool]

    @staticmethod
    def fixed_all(node: str) -> "Support":
        return Support(node, (True,) * 6)

    @staticmethod
    def pinned(node: str) -> "Support":
        return Support(node, (True, True, True, False, False, False))

    @staticmethod
    def roller_z(node: str) -> "Support":
        """Apoyo móvil: solo restringe uz (y no permite rotación de cuerpo rígido: combinar con otros)."""
        return Support(node, (False, False, True, False, False, False))


@dataclass
class LoadCase:
    """Caso de carga elemental. `nodal`: nodo -> (Fx, Fy, Fz, Mx, My, Mz) en ejes globales.
    `member_global_q`: barra -> (qx, qy, qz) uniforme por unidad de longitud en ejes GLOBALES
    (típico de peso propio o carga de piso)."""

    name: str
    nodal: Dict[str, Tuple[float, float, float, float, float, float]] = field(default_factory=dict)
    member_global_q: Dict[str, Tuple[float, float, float]] = field(default_factory=dict)
    self_weight: bool = False
    gravity: Tuple[float, float, float] = (0.0, 0.0, -9.80665)


@dataclass
class Model:
    materials: Dict[str, Material] = field(default_factory=dict)
    sections: Dict[str, Section] = field(default_factory=dict)
    nodes: Dict[str, Node] = field(default_factory=dict)
    members: Dict[str, Member] = field(default_factory=dict)
    supports: List[Support] = field(default_factory=list)
    units: str = "SI: m, N, Pa, N·m"

    # --- construcción ----------------------------------------------------
    def add_material(self, m: Material) -> None:
        self.materials[m.name] = m

    def add_section(self, s: Section) -> None:
        self.sections[s.name] = s

    def add_node(self, id: str, x: float, y: float, z: float) -> None:
        if id in self.nodes:
            raise ModelError(f"Nodo duplicado: {id}")
        self.nodes[id] = Node(id, float(x), float(y), float(z))

    def add_member(self, m: Member) -> None:
        if m.id in self.members:
            raise ModelError(f"Barra duplicada: {m.id}")
        self.members[m.id] = m

    def add_support(self, s: Support) -> None:
        self.supports.append(s)

    # --- validación ------------------------------------------------------
    def validate(self, tol: float = 1e-9) -> None:
        if not self.nodes:
            raise ModelError("El modelo no tiene nodos")
        if not self.members:
            raise ModelError("El modelo no tiene barras")
        if not self.supports:
            raise ModelError("El modelo no tiene apoyos (mecanismo de cuerpo rígido)")
        for node in self.nodes.values():
            if not np.all(np.isfinite(node.xyz)):
                raise ModelError(f"Nodo {node.id}: las coordenadas deben ser finitas")
        allowed = {"rx", "ry", "rz"}
        for m in self.members.values():
            if len(m.releases_i) not in (0, 1, 2, 3) or len(m.releases_j) not in (0, 1, 2, 3):
                raise ModelError(f"Barra {m.id}: liberaciones de extremo inválidas")
            for offset_name in ("rigid_offset_i", "rigid_offset_j"):
                offset = np.asarray(getattr(m, offset_name), dtype=float)
                if offset.shape != (3,) or not np.all(np.isfinite(offset)):
                    raise ModelError(f"Barra {m.id}: {offset_name} debe tener 3 componentes finitas")
            q = np.asarray(m.q_local, dtype=float)
            if q.shape != (3,) or not np.all(np.isfinite(q)):
                raise ModelError(f"Barra {m.id}: q_local debe tener 3 componentes finitas")
            if m.ref_vector is not None:
                r = np.asarray(m.ref_vector, dtype=float)
                if r.shape != (3,) or not np.all(np.isfinite(r)):
                    raise ModelError(f"Barra {m.id}: ref_vector debe tener 3 componentes finitas")
            for n in (m.ni, m.nj):
                if n not in self.nodes:
                    raise ModelError(f"Barra {m.id}: nodo inexistente {n}")
            if m.ni == m.nj:
                raise ModelError(f"Barra {m.id}: nodos iguales")
            if m.material not in self.materials:
                raise ModelError(f"Barra {m.id}: material inexistente {m.material}")
            if m.section not in self.sections:
                raise ModelError(f"Barra {m.id}: sección inexistente {m.section}")
            L = np.linalg.norm(self.nodes[m.nj].xyz - self.nodes[m.ni].xyz)
            if L < tol:
                raise ModelError(f"Barra {m.id}: longitud nula")
            for r in (*m.releases_i, *m.releases_j):
                if r not in allowed:
                    raise ModelError(f"Barra {m.id}: liberación no soportada {r!r}")
        seen = set()
        for s in self.supports:
            if s.node not in self.nodes:
                raise ModelError(f"Apoyo en nodo inexistente {s.node}")
            if len(s.fixed) != 6:
                raise ModelError(f"Apoyo {s.node}: se requieren 6 restricciones")
            if not all(isinstance(v, (bool, np.bool_)) for v in s.fixed):
                raise ModelError(f"Apoyo {s.node}: las restricciones deben ser booleanas")
            if s.node in seen:
                raise ModelError(f"Apoyo duplicado en nodo {s.node}")
            seen.add(s.node)
        # nodos huérfanos (no conectados a ninguna barra) generarían una matriz singular
        used = {n for m in self.members.values() for n in (m.ni, m.nj)}
        orphan = set(self.nodes) - used
        if orphan:
            raise ModelError(f"Nodos sin barras conectadas: {sorted(orphan)}")
