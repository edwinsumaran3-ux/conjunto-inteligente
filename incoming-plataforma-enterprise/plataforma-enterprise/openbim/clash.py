"""Detección de colisiones madura: AABB por envolvente + prueba de solapamiento."""
import numpy as np

def aabb(verts: list[tuple]) -> tuple[np.ndarray, np.ndarray]:
    v = np.array(verts)
    return v.min(axis=0), v.max(axis=0)

def collide(box_a: tuple, box_b: tuple, tolerance: float = 0.0) -> bool:
    lo_a, hi_a = box_a; lo_b, hi_b = box_b
    return np.all(lo_a <= hi_b + tolerance) and np.all(lo_b <= hi_a + tolerance)

def detect_collisions(elements: list[dict]) -> list[dict]:
    """elements: [{GlobalId, verts}] — retorna pares en colisión."""
    clashes = []
    for i in range(len(elements)):
        for j in range(i + 1, len(elements)):
            a, b = elements[i], elements[j]
            if collide(aabb(a["verts"]), aabb(b["verts"])):
                clashes.append({"a": a["GlobalId"], "b": b["GlobalId"],
                                "type": "hard_clash"})
    return clashes
