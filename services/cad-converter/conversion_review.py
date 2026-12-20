from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CONVERTER_VERSION = "2.7.0"
FACTORS_TO_METERS = {
    "m": 1.0,
    "mm": 0.001,
    "cm": 0.01,
    "in": 0.0254,
}


def new_review(content: bytes, filename: str) -> dict:
    return {
        "source": {
            "filename": filename,
            "sha256": hashlib.sha256(content).hexdigest(),
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "converter_version": CONVERTER_VERSION,
        },
        "findings": [],
        "openings": {
            "detected": 0,
            "cut": 0,
            "pending": 0,
        },
        "wall_thicknesses_m": [],
        "verifications": {},
        "approval": None,
    }


def add_finding(
    review: dict,
    finding_id: str,
    rule: str,
    severity: str,
    affected: dict,
    description: str,
    evidence: dict,
    action: str,
    previous: Any,
    new: Any,
    final_status: str,
) -> dict:
    if severity not in {"BLOQUEANTE", "ALTA", "MEDIA", "INFO"}:
        raise ValueError("Severidad de hallazgo no válida.")
    if action not in {
        "CORREGIDO_AUTOMATICO",
        "ASUMIDO_REQUIERE_CONFIRMACION",
        "EXCLUIDO",
        "SIN_ACCION",
    }:
        raise ValueError("Acción de hallazgo no válida.")
    if final_status not in {"RESUELTO", "PENDIENTE"}:
        raise ValueError("Estado final de hallazgo no válido.")
    finding = {
        "id": finding_id,
        "rule": rule,
        "severity": severity,
        "affected": affected,
        "description": description,
        "evidence": evidence,
        "action": action,
        "previous": previous,
        "new": new,
        "final_status": final_status,
    }
    review["findings"].append(finding)
    return finding


def review_scale(doc: Any, review: dict) -> dict:
    raw = int(doc.header.get("$INSUNITS", 0) or 0)
    header_factors = {1: 0.0254, 2: 0.3048, 4: 0.001, 5: 0.01, 6: 1.0}
    declared = header_factors.get(raw)

    values = []
    for entity in doc.modelspace().query("DIMENSION"):
        try:
            measured = float(entity.get_measurement())
            if math.isfinite(measured) and measured > 0:
                values.append(measured)
        except Exception:
            continue

    scores = {}
    for name, factor in FACTORS_TO_METERS.items():
        plausible = sum(
            0.03 <= abs(value * factor) <= 100.0
            for value in values
        ) if values else 0.0
        scores[name] = (plausible / len(values) if values else 0.0)

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    chosen_name, chosen_score = ranked[0]
    runner_score = ranked[1][1] if len(ranked) > 1 else 0.0
    chosen_factor = FACTORS_TO_METERS[chosen_name]

    if not values:
        final_factor = declared or 1.0
        source = "INSUNITS"
        confidence = "MEDIA" if declared else "BAJA"
        status = "PENDIENTE" if not declared else "RESUELTO"
        severity = "MEDIA" if not declared else "INFO"
        action = "ASUMIDO_REQUIERE_CONFIRMACION" if not declared else "SIN_ACCION"
    elif chosen_score >= 0.9 and chosen_score - runner_score >= 0.5:
        final_factor = chosen_factor
        source = "dimension evidence"
        confidence = "ALTA"
        status = "PENDIENTE"
        severity = "ALTA"
        action = "ASUMIDO_REQUIERE_CONFIRMACION"
    elif abs(chosen_score - runner_score) < 1e-9:
        final_factor = declared or 1.0
        source = "INSUNITS/empate"
        confidence = "BAJA"
        status = "PENDIENTE"
        severity = "BLOQUEANTE"
        action = "ASUMIDO_REQUIERE_CONFIRMACION"
    else:
        final_factor = declared or 1.0
        source = "INSUNITS"
        confidence = "BAJA"
        status = "PENDIENTE"
        severity = "BLOQUEANTE"
        action = "ASUMIDO_REQUIERE_CONFIRMACION"

    add_finding(
        review,
        "SCALE-001",
        "scale",
        severity,
        {"entity": "DXF header and dimensions", "layer": None, "handle": None},
        "Unidad aparente o escala declarada requiere revisión.",
        {"declared_factor": declared, "chosen_factor": final_factor, "source": source,
         "scores": scores, "confidence": confidence},
        action,
        declared,
        final_factor,
        status,
    )
    return {
        "factor": final_factor,
        "source": source,
        "confidence": confidence,
    }


def review_walls(doc: Any, recs: list, review: dict) -> dict:
    wall_recs = [rec for rec in recs if getattr(rec, "ifc_class", None) == "IfcWall"]
    thicknesses = []
    for rec in wall_recs:
        verts = getattr(rec, "verts", [])
        if len(verts) >= 4:
            xs = [point[0] for point in verts]
            ys = [point[1] for point in verts]
            dx, dy = max(xs) - min(xs), max(ys) - min(ys)
            thickness = min(dx, dy) if min(dx, dy) > 1e-6 else 0.0
            if 0.08 <= thickness <= 0.45:
                thicknesses.append(round(thickness, 3))
    review["wall_thicknesses_m"] = thicknesses
    if thicknesses:
        counts = {value: thicknesses.count(value) for value in set(thicknesses)}
        frequent = min(counts, key=lambda value: (-counts[value], value))
        evidence = {
            "minimum_m": min(thicknesses),
            "maximum_m": max(thicknesses),
            "most_frequent_m": frequent,
        }
    else:
        evidence = {"minimum_m": None, "maximum_m": None, "most_frequent_m": None}
    add_finding(
        review, "WALL-001", "wall pairing", "INFO",
        {"entity": "wall records", "layer": None, "handle": None},
        "Espesores de muros derivados de la geometría disponible.",
        evidence, "SIN_ACCION", None, evidence, "RESUELTO",
    )
    return evidence


def review_openings(recs: list, stats: dict, review: dict) -> dict:
    openings = [record for record in recs if getattr(record, "ifc_class", None) in {"IfcDoor", "IfcWindow"}]
    cut = int(stats.get("wall_openings_cut_count", 0))
    unapplied = stats.get("wall_openings_unapplied", [])
    pending = len(unapplied)
    review["openings"] = {
        "detected": len(openings),
        "cut": cut,
        "pending": pending,
    }
    if len(openings) != cut + pending:
        add_finding(
            review, "OPENING-CLOSE-001", "opening closure", "BLOQUEANTE",
            {"entity": "openings", "layer": None, "handle": None},
            "Las aberturas detectadas no cierran entre cortadas y pendientes.",
            {"detected": len(openings), "cut": cut, "pending": pending},
            "SIN_ACCION", len(openings), cut + pending, "PENDIENTE",
        )
    for item in unapplied:
        add_finding(
            review, f"OPENING-{item.get('handle') or 'UNKNOWN'}",
            "opening association", "ALTA",
            {"entity": item.get("name"), "layer": None, "handle": item.get("handle")},
            "La abertura no pudo asociarse de forma inequívoca a un muro.",
            {"reason": item.get("reason")},
            "EXCLUIDO", "opening", None, "PENDIENTE",
        )
    return review["openings"]


def review_levels(storeys: list, review: dict) -> dict:
    elevations = sorted(float(getattr(storey, "elev", getattr(storey, "Elevation", 0.0)))
                        for storey in storeys)
    if len(elevations) <= 1:
        add_finding(
            review, "LEVEL-001", "levels", "MEDIA",
            {"entity": "DXF", "layer": None, "handle": None},
            "No existe evidencia suficiente para separar niveles.",
            {"level_count": len(elevations)},
            "ASUMIDO_REQUIERE_CONFIRMACION", None, elevations, "PENDIENTE",
        )
    return {"elevations": elevations}


def review_invented_elements(recs: list, review: dict) -> dict:
    generated = []
    for rec in recs:
        source = getattr(rec, "psets", {}).get("BIMPro_Source", {})
        origin = source.get("Origin") or (
            "GENERATED" if source.get("DXFEntity") == "GENERATED" else "DXF"
        )
        if origin == "GENERATED":
            generated.append(rec)
            add_finding(
                review, f"GENERATED-{getattr(rec, 'handle', 'UNKNOWN')}",
                "invented elements", "ALTA",
                {"entity": getattr(rec, "name", ""), "layer": "AUTO_COMPLETION",
                 "handle": getattr(rec, "handle", "")},
                "El elemento fue generado por auto-completado, no existe en el DXF.",
                {"origin": "GENERATED"},
                "EXCLUIDO", None, getattr(rec, "name", ""), "PENDIENTE",
            )
    return {"generated_count": len(generated)}


def review_ifc_file(ifc_path: str, review: dict) -> dict:
    import ifcopenshell

    checks = {}
    try:
        model = ifcopenshell.open(ifc_path)
        checks["ifc_opens"] = "pass" if model.schema == "IFC4" else "fail"
        global_ids = [root.GlobalId for root in model.by_type("IfcRoot") if getattr(root, "GlobalId", None)]
        checks["unique_global_ids"] = (
            "pass" if len(global_ids) == len(set(global_ids)) else "fail"
        )
    except Exception:
        checks = {
            "ifc_opens": "fail",
            "unique_global_ids": "not-run",
        }
    review["verifications"].update(checks)
    return checks


def evaluate_gate(review: dict) -> dict:
    findings = review["findings"]
    pending = any(item["final_status"] == "PENDIENTE" for item in findings)
    failures = any(status in {"fail", "not-run", "blocked"}
                   for status in review["verifications"].values())
    approval = review.get("approval")
    if approval:
        try:
            ifc_hash = approval.get("ifc_sha256")
            approval_hash = approval.get("hash_at_approval")
            if ifc_hash and ifc_hash != approval_hash:
                approval = None
                review["approval"] = None
        except Exception:
            approval = None

    if not review["verifications"]:
        state = "BORRADOR"
    elif failures:
        state = "BORRADOR"
    elif pending:
        state = "BORRADOR"
    elif approval:
        state = "OFICIAL"
    else:
        state = "LISTO_PARA_REVISION"
    return {
        "state": state,
        "pending_findings": sum(item["final_status"] == "PENDIENTE" for item in findings),
        "requires_professional_review": state != "OFICIAL",
        "control_ready": state == "OFICIAL",
    }


def build_report(review: dict) -> dict:
    gate = evaluate_gate(review)
    return {
        "header": review["source"],
        "gate": gate,
        "openings": review["openings"],
        "findings": review["findings"],
        "verifications": review["verifications"],
        "approval": review["approval"],
    }


def build_markdown_report(review: dict) -> str:
    report = build_report(review)
    header = report["header"]
    gate = report["gate"]
    lines = [
        "# Informe de conversión DXF a IFC",
        "",
        f"- Archivo: `{header['filename']}`",
        f"- SHA-256: `{header['sha256']}`",
        f"- Fecha: `{header['generated_at_utc']}`",
        f"- Versión: `{header['converter_version']}`",
        f"- Estado: **{gate['state']}**",
        "",
        "## Aberturas",
        f"- Detectadas: {review['openings']['detected']}",
        f"- Cortadas: {review['openings']['cut']}",
        f"- Pendientes: {review['openings']['pending']}",
        "",
        "## Hallazgos",
        "| Falta o falla | Medida tomada | Pendiente |",
        "|---|---|---|",
    ]
    for finding in review["findings"]:
        pending = "Sí" if finding["final_status"] == "PENDIENTE" else "No"
        evidence = str(finding["evidence"]).replace("|", "\\|")
        lines.append(
            f"| {finding['description'].replace('|', '\\|')} "
            f"| {evidence} | {pending} |"
        )
    lines.extend(["", "## Verificación IFC"])
    for name, status in review["verifications"].items():
        lines.append(f"- {name}: `{status}`")
    if not review["verifications"]:
        lines.append("- No ejecutada")
    return "\n".join(lines) + "\n"


def create_human_approval(
    approval_path: str,
    who: str,
    report_version: str,
    ifc_path: str,
) -> dict:
    if not who or not who.strip():
        raise ValueError("Se requiere el nombre del aprobador.")
    ifc_hash = hashlib.sha256(Path(ifc_path).read_bytes()).hexdigest()
    approval = {
        "who": who.strip(),
        "when_utc": datetime.now(timezone.utc).isoformat(),
        "report_version": report_version,
        "ifc_sha256": ifc_hash,
        "hash_at_approval": ifc_hash,
    }
    Path(approval_path).write_text(
        __import__("json").dumps(approval, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return approval

