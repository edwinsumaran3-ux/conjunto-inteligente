"""FEM 3D de pórticos: ensamblaje, GL, cargas nodales y desplazamientos."""
import numpy as np

E, G = 200e9, 77e9  # acero (Pa)

def beam_stiffness_3d(L: float, A: float, Iy: float, Iz: float, J: float) -> np.ndarray:
    k = np.zeros((12, 12))
    ax = E * A / L
    k[0,0]=k[6,6]=ax; k[0,6]=k[6,0]=-ax
    for i, I, c in ((1, Iz, 12*E*Iz/L**3), (2, Iy, 12*E*Iy/L**3)):
        k[i,i]=k[i+6,i+6]=c; k[i,i+6]=k[i+6,i]=-c
    # flexión, torsión, cortante (elemento Timoshenko simplificado)
    k[3,3]=k[9,9]=G*J/L; k[3,9]=k[9,3]=-G*J/L
    return k + np.triu(k, 1).T  # simetrizar

class Model3D:
    def __init__(self, n_nodes: int):
        self.K = np.zeros((6*n_nodes, 6*n_nodes))
        self.F = np.zeros(6*n_nodes)
        self.fixed: set[int] = set()

    def add_element(self, n1: int, n2: int, section: dict) -> None:
        k = beam_stiffness_3d(section["L"], section["A"], section["Iy"], section["Iz"], section["J"])
        dofs = [6*n1+i for i in range(6)] + [6*n2+i for i in range(6)]
        for a in range(12):
            for b in range(12):
                self.K[dofs[a], dofs[b]] += k[a, b]

    def fix(self, node: int) -> None:
        self.fixed.update(range(6*node, 6*node+6))

    def add_nodal_load(self, node: int, fx: float, fy: float, fz: float=0) -> None:
        self.F[6*node:6*node+3] += [fx, fy, fz]

    def solve(self) -> dict:
        free = np.array([i for i in range(len(self.F)) if i not in self.fixed])
        u = np.zeros(len(self.F))
        if len(free):
            u[free] = np.linalg.solve(self.K[np.ix_(free, free)], self.F[free])
        reactions = self.K @ u
        return {"displacements": u.tolist(),
                "reactions_kN": reactions.tolist(),
                "max_deflection_m": float(np.abs(u).max())}

    def verify_deflection(self, u: np.ndarray, L: float, limit: float | None = None) -> bool:
        limit = limit or L / 240
        """Criterio L/240 (NSR-10 B.4.2)."""
        return float(np.abs(u).max()) <= limit
