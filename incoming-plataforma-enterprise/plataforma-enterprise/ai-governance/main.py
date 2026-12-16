"""API de IA gobernada: RAG, entrenamiento, evaluación, promoción, reversión."""
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from rag import GovernedRAG
from registry import ModelRegistry
from eval import comparative_eval, curated_dataset

app = FastAPI(title="AI Governance", version="1.0.0")
rag = GovernedRAG()
reg = ModelRegistry()

class TrainRequest(BaseModel):
    name: str; version: str; metrics: dict; approved_by: str

class PromoteRequest(BaseModel):
    name: str; version: str; actor: str

@app.post("/api/v1/ai/ingest")
def ingest(tenant: str, chunk: str, source: str, actor: str = "curator"):
    rag.ingest(tenant, chunk, source, actor)
    return {"ingested": True, "tenant": tenant, "source": source}

@app.post("/api/v1/ai/query")
def query(tenant: str, q: str):
    return rag.answer(tenant, q)

@app.post("/api/v1/ai/train")
def train(req: TrainRequest):
    mv = reg.train(req.name, req.version, req.metrics, req.approved_by)
    return {"registered": f"{req.name}@{req.version}", "stage": mv.stage}

@app.post("/api/v1/ai/promote")
def promote(req: PromoteRequest):
    try:
        mv = reg.promote(req.name, req.version, req.actor)
        return {"stage": mv.stage}
    except PermissionError as e:
        raise HTTPException(403, str(e))

@app.post("/api/v1/ai/rollback")
def rollback(name: str, to_version: str, actor: str):
    mv = reg.rollback(name, to_version, actor)
    return {"stage": mv.stage, "version": mv.version, "rolled_back_by": actor}

@app.get("/api/v1/ai/evaluate")
def evaluate():
    def baseline(q: str):
        return rag.answer("default", q)["answer"]
    return comparative_eval(baseline)

@app.get("/api/v1/ai/audit")
def audit(): return reg.audit()

@app.get("/health")
def health(): return {"status": "ok", "dataset": f"{len(curated_dataset())} items"}
