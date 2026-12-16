"""RAG gobernado: recuperación con permisos, citas obligatorias, filtro tenant."""
import numpy as np

class GovernedRAG:
    """Embedder determinista (hashing) para demostración; intercambiable por API real."""
    def __init__(self, dim: int = 384):
        self.dim = dim
        self.store: list[dict] = []   # {tenant, chunk, vec, source}

    def embed(self, text: str) -> np.ndarray:
        h = np.zeros(self.dim)
        for tok in text.lower().split():
            h[hash(tok) % self.dim] += 1.0
        return h / (np.linalg.norm(h) + 1e-9)

    def ingest(self, tenant: str, chunk: str, source: str, actor: str) -> None:
        # gobierno: trazabilidad obligatoria del origen
        self.store.append({"tenant": tenant, "chunk": chunk,
                           "vec": self.embed(chunk), "source": source,
                           "ingested_by": actor})

    def retrieve(self, tenant: str, query: str, k: int = 5) -> list[dict]:
        # aislamiento por tenant: nunca se cruza contexto
        q = self.embed(query)
        cands = [d for d in self.store if d["tenant"] == tenant]
        scored = sorted(cands, key=lambda d: -float(q @ d["vec"]))
        # política: toda respuesta debe citar fuente; chunks sin fuente se rechazan
        return [{"chunk": d["chunk"], "source": d["source"],
                 "score": round(float(q @ d["vec"]), 3)} for d in scored[:k]
                if d["source"]]

    def answer(self, tenant: str, query: str) -> dict:
        hits = self.retrieve(tenant, query)
        return {"query": query, "answer": hits[0]["chunk"] if hits else "sin_contexto",
                "citations": [h["source"] for h in hits[:3]],
                "governed": True}
