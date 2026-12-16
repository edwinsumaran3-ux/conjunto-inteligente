"""Evaluación comparativa contra línea base con conjunto curado."""
import numpy as np

def curated_dataset() -> list[tuple[str, str]]:
    """Dataset curado y aprobado (pregunta, respuesta esperada contenida)."""
    return [
        ("¿Diámetro de columna de hidrantes?", "DN100"),
        ("Combinación sísmica ACI 318", "1.2D+1.0E+1.0L"),
        ("Caída de tensión máxima", "3%"),
    ]

def comparative_eval(model_answer_fn) -> dict:
    """Accuracy = fracción de respuestas que contienen la respuesta esperada."""
    ds = curated_dataset()
    hits = sum(1 for q, expected in ds if expected.lower()
               in str(model_answer_fn(q)).lower())
    base = 1 / len(ds)
    return {"accuracy": hits / len(ds), "baseline_random": round(base, 3),
            "n_eval": len(ds), "passed": hits / len(ds) >= 0.9}
