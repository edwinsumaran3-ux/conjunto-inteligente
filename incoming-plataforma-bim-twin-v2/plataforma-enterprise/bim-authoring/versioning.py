"""Versionado formal + comparación de modelos (diff semántico)."""
from dataclasses import dataclass, asdict
import json, hashlib

@dataclass
class Revision:
    rev_id: int
    model: dict
    author: str
    comment: str

class ModelHistory:
    def __init__(self):
        self.revisions: list[Revision] = []

    def commit(self, model: dict, author: str, comment: str) -> int:
        rid = len(self.revisions) + 1
        self.revisions.append(Revision(rid, model, author, comment))
        return rid

    def hash(self, rev_id: int) -> str:
        m = self.revisions[rev_id - 1].model
        return hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()

    def diff(self, a: int, b: int) -> dict:
        """Comparación semántica entre revisiones: añadidos, eliminados, modificados."""
        A, B = self.revisions[a-1].model, self.revisions[b-1].model
        def index(m): return {e["GlobalId"]: e for e in m.get("elements", [])}
        ia, ib = index(A), index(B)
        return {
            "added": [g for g in ib if g not in ia],
            "removed": [g for g in ia if g not in ib],
            "modified": [g for g in ia if g in ib and ia[g] != ib[g]],
        }
