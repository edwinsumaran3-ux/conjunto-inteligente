from __future__ import annotations

import hashlib
import json
import math
import uuid
import zipfile
import io
from dataclasses import dataclass
from typing import Iterable

import numpy as np


def _finite(value: float, name: str) -> float:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f"{name} debe ser finito")
    return value


@dataclass
class WallFamily:
    length: float
    height: float
    thickness: float

    def regenerate(self) -> dict:
        length = _finite(self.length, "length")
        height = _finite(self.height, "height")
        thickness = _finite(self.thickness, "thickness")
        if length < 0.1 or length > 50:
            raise ValueError("length fuera del rango admitido")
        if height < 0.1 or height > 10:
            raise ValueError("height fuera del rango admitido")
        if thickness < 0.05 or thickness > 1:
            raise ValueError("thickness fuera del rango admitido")
        return {
            "Length": length,
            "Height": height,
            "Thickness": thickness,
            "Area": length * height,
            "Volume": length * height * thickness,
        }


def wall_solid(length: float, height: float, thickness: float) -> dict:
    length = _finite(length, "length")
    height = _finite(height, "height")
    thickness = _finite(thickness, "thickness")
    t = thickness / 2
    verts = [(x, y, z) for x in (0.0, length) for y in (-t, t) for z in (0.0, height)]
    faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return {"type": "PARAMETRIC_WALL_PRIMITIVE", "verts": verts, "faces": faces}


def grid_axes(spacing_x: float, spacing_y: float, nx: int, ny: int) -> dict:
    if nx < 1 or nx > 100 or ny < 1 or ny > 100:
        raise ValueError("nx y ny deben estar entre 1 y 100")
    spacing_x = _finite(spacing_x, "spacing_x")
    spacing_y = _finite(spacing_y, "spacing_y")
    if spacing_x <= 0 or spacing_y <= 0:
        raise ValueError("spacing debe ser mayor que cero")
    return {
        "axes": [
            *[{"name": f"A-{i + 1}", "dir": "X", "offset": i * spacing_x} for i in range(nx)],
            *[{"name": f"{i + 1}-1", "dir": "Y", "offset": i * spacing_y} for i in range(ny)],
        ]
    }


def levels(base: float, count: int, floor_height: float) -> list[dict]:
    base = _finite(base, "base")
    floor_height = _finite(floor_height, "floor_height")
    if count < 1 or count > 200:
        raise ValueError("count debe estar entre 1 y 200")
    if floor_height <= 0:
        raise ValueError("floor_height debe ser mayor que cero")
    return [{"name": f"N{i}", "elevation": base + i * floor_height} for i in range(count)]


def required_diameter(Q_m3s: float, L_m: float, hf_max_m: float, C: float = 130.0) -> float:
    Q_m3s = _finite(Q_m3s, "Q")
    L_m = _finite(L_m, "L")
    hf_max_m = _finite(hf_max_m, "hf_max")
    C = _finite(C, "C")
    if Q_m3s <= 0 or L_m <= 0 or hf_max_m <= 0 or C <= 0:
        raise ValueError("Q, L, hf_max y C deben ser mayores que cero")
    S = hf_max_m / L_m
    return (Q_m3s / (0.2785 * C * S**0.54)) ** (1 / 2.63)


def pressure_drop(Q_m3s: float, D_m: float, L_m: float, C: float = 130.0) -> float:
    Q_m3s = _finite(Q_m3s, "Q")
    D_m = _finite(D_m, "D")
    L_m = _finite(L_m, "L")
    C = _finite(C, "C")
    if D_m <= 0 or L_m < 0 or Q_m3s < 0:
        raise ValueError("Q, D y L fuera de rango")
    if Q_m3s == 0:
        return 0.0
    area = math.pi * D_m**2 / 4
    velocity = Q_m3s / area
    slope = (velocity / (0.354 * C * D_m**0.63)) ** (1 / 0.54)
    return slope * L_m


def voltage_drop_1ph(I_A: float, L_m: float, S_mm2: float, V: float = 120.0, rho: float = 0.0172) -> float:
    I_A = _finite(I_A, "I")
    L_m = _finite(L_m, "L")
    S_mm2 = _finite(S_mm2, "S")
    V = _finite(V, "V")
    if I_A < 0 or L_m < 0 or S_mm2 <= 0 or V <= 0:
        raise ValueError("I, L, S y V fuera de rango")
    dV = 2 * rho * L_m * I_A / S_mm2
    return 100 * dV / V


def breaker_size(I_A: float) -> int:
    I_A = _finite(I_A, "I")
    if I_A <= 0:
        raise ValueError("I debe ser mayor que cero")
    standardized = [15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175, 200]
    return next((value for value in standardized if value >= I_A), 225)


def gas_pipe_diameter(total_btu_h: float, length_ft: float) -> str:
    total_btu_h = _finite(total_btu_h, "total_btu_h")
    length_ft = _finite(length_ft, "length_ft")
    if total_btu_h < 0 or length_ft < 0:
        raise ValueError("BTU/h y longitud fuera de rango")
    cfh = (total_btu_h / 1000) * 1.10
    table = [(10, 165, "1/2"), (20, 105, "3/4"), (40, 77, "3/4"),
             (60, 62, "3/4"), (80, 52, "1"), (100, 46, "1")]
    for maximum_length, capacity, diameter in table:
        if length_ft <= maximum_length and cfh <= capacity:
            return diameter
    return "1-1/4"


def detect_collisions(elements: Iterable[dict]) -> list[dict]:
    items = list(elements)
    collisions = []
    for index, first in enumerate(items):
        if "verts" not in first or "GlobalId" not in first:
            raise ValueError("Cada elemento requiere GlobalId y verts")
        a = np.asarray(first["verts"], dtype=float)
        if a.ndim != 2 or a.shape[1] != 3:
            raise ValueError("verts debe contener puntos XYZ")
        for second in items[index + 1:]:
            if "verts" not in second or "GlobalId" not in second:
                raise ValueError("Cada elemento requiere GlobalId y verts")
            b = np.asarray(second["verts"], dtype=float)
            if b.ndim != 2 or b.shape[1] != 3:
                raise ValueError("verts debe contener puntos XYZ")
            if np.all(a.min(axis=0) <= b.max(axis=0)) and np.all(b.min(axis=0) <= a.max(axis=0)):
                collisions.append({"a": first["GlobalId"], "b": second["GlobalId"], "type": "hard_clash"})
    return collisions


class BCFStore:
    def __init__(self) -> None:
        self.topics: dict[str, dict] = {}

    def create_topic(self, title: str, topic_type: str = "Clash", priority: str = "High", author: str = "coordinator") -> str:
        if not title.strip():
            raise ValueError("title es obligatorio")
        topic_guid = str(uuid.uuid4())
        self.topics[topic_guid] = {
            "guid": topic_guid,
            "title": title,
            "topic_type": topic_type,
            "topic_status": "Open",
            "priority": priority,
            "author": author,
            "comments": [],
        }
        return topic_guid

    def resolve(self, topic_guid: str) -> None:
        if topic_guid not in self.topics:
            raise KeyError("topic no existe")
        self.topics[topic_guid]["topic_status"] = "Resolved"

    def export_zip(self) -> bytes:
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("bcf.version", '<?xml version="1.0"?><Version VersionId="2.1"/>')
            for guid, topic in self.topics.items():
                markup = {
                    "Topic": {
                        "@Guid": guid,
                        "Title": topic["title"],
                        "TopicType": topic["topic_type"],
                        "TopicStatus": topic["topic_status"],
                        "Priority": topic["priority"],
                    },
                    "Comment": topic["comments"],
                }
                archive.writestr(f"{guid}/markup.bcf", json.dumps(markup, indent=2, ensure_ascii=False))
        return output.getvalue()


class ModelHistory:
    def __init__(self) -> None:
        self.revisions: list[dict] = []

    def commit(self, model: dict, author: str, comment: str) -> dict:
        if not author.strip() or not comment.strip():
            raise ValueError("author y comment son obligatorios")
        revision = len(self.revisions) + 1
        canonical = json.dumps(model, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        self.revisions.append({"rev": revision, "model": model, "author": author, "comment": comment, "sha256": digest})
        return {"rev": revision, "sha256": digest}

    def diff(self, a: int, b: int) -> dict:
        if a < 1 or b < 1 or a > len(self.revisions) or b > len(self.revisions):
            raise IndexError("revisión fuera de rango")
        def index(model: dict) -> dict:
            return {element["GlobalId"]: element for element in model.get("elements", []) if "GlobalId" in element}
        left = index(self.revisions[a - 1]["model"])
        right = index(self.revisions[b - 1]["model"])
        return {
            "added": [guid for guid in right if guid not in left],
            "removed": [guid for guid in left if guid not in right],
            "modified": [guid for guid in left if guid in right and left[guid] != right[guid]],
        }


@dataclass
class SLOReport:
    availability: float
    p95_latency_ms: float
    error_rate: float
    burn_rate: float
    alerts: list[str]


def calculate_slo(uptime_s: float, total_s: float, latencies_ms: list[float], errors: int, requests: int) -> SLOReport:
    uptime_s = _finite(uptime_s, "uptime")
    total_s = _finite(total_s, "total")
    errors = int(errors)
    requests = int(requests)
    if uptime_s < 0 or total_s <= 0 or errors < 0 or requests < 0:
        raise ValueError("Métricas fuera de rango")
    values = [_finite(value, "latency") for value in latencies_ms]
    availability = uptime_s / total_s
    p95 = float(sorted(values)[int(0.95 * (len(values) - 1))]) if values else 0.0
    error_rate = errors / max(requests, 1)
    budget = 1 - 0.999
    burn_rate = max(0.0, (1 - availability) / budget)
    alerts = []
    if availability < 0.999:
        alerts.append("SLOAvailabilityBurn")
    if p95 > 400:
        alerts.append("HighLatencyP95")
    if error_rate > 0.01:
        alerts.append("ErrorBudgetBurn")
    return SLOReport(availability, p95, error_rate, burn_rate, alerts)


class ModelRegistry:
    def __init__(self) -> None:
        self.versions: dict[str, dict] = {}

    def register_candidate(self, name: str, version: str, metrics: dict, tenant_id: str, approved_by: str) -> dict:
        if not name.strip() or not version.strip():
            raise ValueError("name y version son obligatorios")
        accuracy = float(metrics.get("accuracy", 0.0))
        if not math.isfinite(accuracy) or accuracy < 0.90:
            raise ValueError("accuracy no alcanza el gate mínimo 0.90")
        key = f"{tenant_id}:{name}:{version}"
        if key in self.versions:
            raise ValueError("la versión ya existe")
        record = {
            "tenant_id": tenant_id,
            "name": name,
            "version": version,
            "stage": "candidate",
            "metrics": metrics,
            "approved_by": approved_by,
            "persistence_status": "IN_MEMORY_ONLY",
            "training_status": "NOT_AVAILABLE",
        }
        self.versions[key] = record
        return record

    def promote(self, tenant_id: str, name: str, version: str, actor: str) -> dict:
        key = f"{tenant_id}:{name}:{version}"
        record = self.versions.get(key)
        if record is None:
            raise KeyError("modelo no encontrado")
        accuracy = float(record["metrics"].get("accuracy", 0.0))
        if accuracy < 0.90:
            raise PermissionError("promoción rechazada por gobierno de IA")
        for candidate_key, candidate in self.versions.items():
            if candidate_key.startswith(f"{tenant_id}:{name}:"):
                candidate["stage"] = "archived"
        record["stage"] = "production"
        record["promoted_by"] = actor
        return record

    def rollback(self, tenant_id: str, name: str, version: str, actor: str) -> dict:
        key = f"{tenant_id}:{name}:{version}"
        record = self.versions.get(key)
        if record is None:
            raise KeyError("modelo no encontrado")
        for candidate_key, candidate in self.versions.items():
            if candidate_key.startswith(f"{tenant_id}:{name}:"):
                candidate["stage"] = "archived"
        record["stage"] = "production"
        record["rolled_back_by"] = actor
        return record


class VibrationMonitor:
    def __init__(self, window: int = 256) -> None:
        if window < 2:
            raise ValueError("window debe ser mayor que uno")
        self.window = window
        self.samples: list[float] = []

    def push(self, sample: float) -> dict:
        sample = _finite(sample, "sample")
        self.samples.append(sample)
        if len(self.samples) < self.window:
            return {"ready": False, "action": "collecting", "sample_count": len(self.samples)}
        window = np.asarray(self.samples[-self.window:], dtype=float)
        rms = float(np.sqrt(np.mean(window**2)))
        std = float(window.std())
        kurtosis = float(((window - window.mean())**4).mean() / (std**4 + 1e-9))
        anomaly = rms > 2.0 * std + abs(float(window.mean())) or kurtosis > 4.0
        return {
            "ready": True,
            "rms": rms,
            "kurtosis": kurtosis,
            "anomaly": bool(anomaly),
            "action": "orden_mantenimiento_solicitada" if anomaly else "ok",
            "professional_validation_required": True,
            "delivery_state": "DRAFT",
        }


def remaining_useful_life(current_mm: float, wear_rate_mm_h: float) -> float:
    current_mm = _finite(current_mm, "current_mm")
    wear_rate_mm_h = _finite(wear_rate_mm_h, "wear_rate_mm_h")
    if wear_rate_mm_h < 0:
        raise ValueError("wear_rate_mm_h no puede ser negativo")
    if wear_rate_mm_h == 0:
        return float("inf")
    return max(0.0, (current_mm - 2.0) / wear_rate_mm_h)
