"""Registro de modelos: entrenamiento aprobado → evaluación → promoción/reversión."""
from dataclasses import dataclass, field
from datetime import datetime
import json

@dataclass
class ModelVersion:
    name: str
    version: str
    stage: str = "candidate"          # candidate → staging → production
    metrics: dict = field(default_factory=dict)
    approved_by: str | None = None
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

class ModelRegistry:
    PROMOTION_GATES = {"min_accuracy": 0.90, "max_regression": 0.02}

    def __init__(self):
        self.versions: list[ModelVersion] = []

    def train(self, name: str, version: str, metrics: dict, approved_by: str) -> ModelVersion:
        if metrics.get("accuracy", 0) < self.PROMOTION_GATES["min_accuracy"]:
            raise ValueError("accuracy bajo el mínimo aprobado para registrar candidato")
        mv = ModelVersion(name, version, metrics=metrics, approved_by=approved_by)
        self.versions.append(mv)
        return mv

    def evaluate(self, name: str, accuracy: float, eval_set: str) -> bool:
        prod = self.production(name)
        gate = self.PROMOTION_GATES
        if prod and prod.metrics.get("accuracy", 0) - accuracy > gate["max_regression"]:
            return False
        return accuracy >= gate["min_accuracy"]

    def promote(self, name: str, version: str, actor: str) -> ModelVersion:
        mv = next(v for v in self.versions if v.name == name and v.version == version)
        if not self.evaluate(name, mv.metrics["accuracy"], "prod_holdout"):
            raise PermissionError(f"Promoción rechazada por gobierno de IA: {actor}")
        for v in self.versions:                 # solo uno en producción
            if v.name == name: v.stage = "archived" if v is not mv else "production"
        mv.stage = "production"
        return mv

    def rollback(self, name: str, to_version: str, actor: str) -> ModelVersion:
        mv = next(v for v in self.versions if v.name == name and v.version == to_version)
        mv.stage = "production"
        for v in self.versions:
            if v.name == name and v is not mv:
                v.stage = "archived"
        mv.metrics["rollback_by"] = actor     # reversión controlada trazada
        return mv

    def production(self, name: str) -> ModelVersion | None:
        return next((v for v in self.versions if v.name == name and v.stage == "production"), None)

    def audit(self) -> str:
        return json.dumps([v.__dict__ for v in self.versions], indent=2)
