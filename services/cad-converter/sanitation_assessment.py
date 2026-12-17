from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any


def build_sanitation_assessment(
    preflight: dict[str, Any],
    records: list[Any],
    classification_summary: dict[str, Any],
    unit_decision: dict[str, Any],
    roof_configuration: str,
    takeoff_summary: dict[str, Any],
    mep_system_proposals: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    categories = Counter(record.category for record in records)
    ifc_classes = Counter(record.ifc_class for record in records)
    disciplines = preflight.get("discipline_coverage", {})
    layer_analysis = preflight.get("layer_analysis", {})
    ambiguous_count = int(layer_analysis.get("ambiguous_entity_count", 0))
    excluded_count = int(classification_summary.get("excluded_entity_count", 0))
    excluded_reasons = classification_summary.get("excluded_entity_reason_counts", {})
    structure_status = disciplines.get("structure", {}).get("status", "NOT_ASSESSED")
    mep_status = disciplines.get("mep", {}).get("status", "NOT_ASSESSED")
    material_count = int(takeoff_summary.get("material_specified_count", 0))
    quantity_count = int(takeoff_summary.get("element_count", len(records)))

    completed = [
        {
            "item": "Unidad de coordenadas",
            "status": unit_decision.get("status", "REVIEW_REQUIRED"),
            "details": (
                f"Interpretación {unit_decision.get('selected_interpretation')}; "
                f"factor {unit_decision.get('factor_to_meters')} m por unidad. "
                f"Modo de decisión: {unit_decision.get('selection_mode', 'not_recorded')}."
            ),
        },
        {
            "item": "Geometría BIM preliminar",
            "status": "GENERATED_AS_PROPOSAL",
            "details": (
                f"{len(records)} elementos IFC generados con clasificación explícita o reglas "
                "geométricas provisionales. Las extrusiones y dimensiones inferidas requieren "
                "cotejo con planos, cortes y especificaciones."
            ),
        },
        {
            "item": "Trazabilidad IFC",
            "status": "SOURCE_PROVENANCE_ATTACHED",
            "details": (
                "Los elementos generados conservan procedencia DXF y estado de revisión; "
                f"se detectaron {preflight.get('source', {}).get('entity_count_modelspace', 0)} "
                "entidades en modelspace."
            ),
        },
        {
            "item": "Cantidades geométricas",
            "status": "PRELIMINARY_ONLY",
            "details": (
                f"{quantity_count} elementos con takeoff preliminar; "
                f"{material_count} elementos tienen material especificado en el takeoff."
            ),
        },
    ]
    if roof_configuration in {"pitched", "residential-slabs-015-pitched"}:
        completed.append({
            "item": "Cubierta a dos aguas",
            "status": "PROPOSED_ASSUMPTION_REQUIRES_REVIEW",
            "details": (
                "Se generó geometría preliminar con pendiente asumida del 30 % y espesor de "
                "0,15 m; no define estructura, material, impermeabilización ni drenaje."
            ),
        })
    if roof_configuration in {"residential-slabs-015", "residential-slabs-015-pitched"}:
        completed.append({
            "item": "Losas residenciales provisionales",
            "status": "PROPOSED_ASSUMPTION_REQUIRES_REVIEW",
            "details": (
                "Se generaron losas preliminares con 0,15 m de espesor y huella inferida; "
                "no define refuerzo, sistema estructural ni acabado."
            ),
        })

    gaps = []
    if ambiguous_count:
        gaps.append({
            "id": "AMBIGUOUS_CLASSIFICATION",
            "severity": "BLOCKING",
            "status": "UNRESOLVED",
            "finding": (
                f"{ambiguous_count} entidades de capas mixtas no se asignaron a puerta o ventana "
                "sin evidencia inequívoca."
            ),
            "required_action": (
                "Revisar cada entidad contra la planta arquitectónica; separar capas o confirmar "
                "el tipo y dimensiones de cada abertura. Mantener el handle DXF como referencia."
            ),
            "responsible": "Arquitecto / modelador BIM",
        })
    if excluded_count:
        gaps.append({
            "id": "EXCLUDED_SOURCE_ENTITIES",
            "severity": "BLOCKING",
            "status": "REQUIRES_RECONCILIATION",
            "finding": (
                f"El conversor registró {excluded_count} exclusiones por clasificación, geometría "
                "o filtros espaciales. Los motivos se detallan en classification_summary; los "
                "conteos por motivo no deben sumarse como entidades únicas."
            ),
            "required_action": (
                "Revisar el listado de exclusiones y contrastar con el DXF/PDF de origen; clasificar "
                "como anotación, elemento fuera de alcance o elemento BIM faltante."
            ),
            "responsible": "Arquitecto / coordinador BIM",
        })
    if structure_status != "EVIDENCE_FOUND":
        gaps.append({
            "id": "STRUCTURAL_DISCIPLINE_NOT_EVIDENCED",
            "severity": "BLOCKING",
            "status": "NOT_DETECTED_IN_LAYER_NAMES",
            "finding": (
                "El preanálisis no encontró evidencia estructural en nombres de capa. Esto no "
                "demuestra que la estructura no exista en otras hojas o archivos."
            ),
            "required_action": (
                "Aportar planos estructurales, ejes, cimentación, columnas, vigas, losas, "
                "especificaciones, cargas y memoria de cálculo aprobada; coordinar el modelo "
                "estructural con arquitectura."
            ),
            "responsible": "Ingeniero estructural",
        })
    if mep_status != "EVIDENCE_FOUND":
        gaps.append({
            "id": "MEP_DISCIPLINE_NOT_EVIDENCED",
            "severity": "BLOCKING",
            "status": "CONCEPTUAL_ONLY" if mep_system_proposals else "NOT_DETECTED_IN_LAYER_NAMES",
            "finding": (
                (
                    "El IFC incluye grupos MEP conceptuales para el perfil residencial Colombia, "
                    "pero no contiene rutas, componentes, conexiones ni capacidades."
                    if mep_system_proposals else
                    "El preanálisis no encontró evidencia MEP en los nombres de capa; no se "
                    "demostró una red física con componentes, conexiones ni capacidades."
                )
            ),
            "required_action": (
                "Aportar planos coordinados por disciplina; completar equipos, diámetros, "
                "capacidades, materiales, conexiones y puntos de control con profesionales responsables."
            ),
            "responsible": "Especialistas MEP",
        })
    for ifc_class, label, gap_id in (
        ("IfcDoor", "puertas", "DOORS_NOT_MODELED"),
        ("IfcWindow", "ventanas", "WINDOWS_NOT_MODELED"),
    ):
        if ifc_classes[ifc_class] == 0:
            gaps.append({
                "id": gap_id,
                "severity": "BLOCKING",
                "status": "NOT_FOUND_IN_SOURCE_EVIDENCE",
                "finding": f"No se generaron {label} desde las entidades y capas reconocibles del DXF.",
                "required_action": (
                    "Aportar o confirmar las capas, bloques, cuadro de vanos y dimensiones de "
                    f"{label}; no se crearán elementos sin evidencia geométrica verificable."
                ),
                "responsible": "Arquitecto / modelador BIM",
            })
    for proposal in mep_system_proposals or []:
        gaps.append({
            "id": f"MEP_{str(proposal['discipline']).upper()}_DESIGN_REQUIRED",
            "severity": "BLOCKING",
            "status": "CONCEPTUAL_PENDING_REVIEW",
            "finding": (
                f"{proposal['name']}: {proposal['proposal']} No se generaron rutas ni componentes "
                "físicos en el IFC."
            ),
            "required_action": (
                f"Completar y validar profesionalmente: {proposal['missing_inputs']} "
                "Asignar equipos y sensores antes de habilitar control digital."
            ),
            "responsible": "Especialista de la disciplina",
        })
    if material_count < quantity_count:
        gaps.append({
            "id": "MATERIAL_AND_SPECIFICATION_DATA",
            "severity": "BLOCKING",
            "status": "INCOMPLETE",
            "finding": (
                f"Solo {material_count} de {quantity_count} elementos del takeoff tienen material "
                "especificado; este dato no equivale a una especificación aprobada ni a precio."
            ),
            "required_action": (
                "Completar códigos y especificaciones de materiales, unidad de compra, desperdicio "
                "y composición de partidas con planos, memorias y fichas técnicas aprobadas."
            ),
            "responsible": "Arquitecto / ingenieros de disciplina / presupuestista",
        })
    roof_status = {
        "pitched": "PROPOSED_GEOMETRY_REQUIRES_ENGINEERING",
        "residential-slabs-015": "PROPOSED_GEOMETRY_REQUIRES_ENGINEERING",
        "residential-slabs-015-pitched": "PROPOSED_GEOMETRY_REQUIRES_ENGINEERING",
        "none": "NOT_GENERATED",
    }.get(roof_configuration, "NOT_ASSESSED")
    roof_finding = (
        "No se generaron cubierta ni losas provisionales por configuración seleccionada."
        if roof_configuration == "none"
        else (
            "La cubierta/losas son geometrías propuestas con supuestos; no equivalen a diseño "
            "estructural, especificación aprobada ni detalle constructivo."
        )
    )
    gaps.append({
        "id": "ROOF_AND_SLAB_DESIGN",
        "severity": "BLOCKING",
        "status": roof_status,
        "finding": roof_finding,
        "required_action": (
            "Aportar plantas de cubierta y estructura, cortes, pendientes, espesores, "
            "impermeabilización, drenajes y detalles; validar o reemplazar la propuesta."
        ),
        "responsible": "Arquitecto / ingeniero estructural",
    })
    gaps.append({
        "id": "MARKET_PRICES_AND_COST_BUILDUP",
        "severity": "BLOCKING",
        "status": "NOT_RUN_FOR_THIS_CONVERSION",
        "finding": (
            "La conversión DXF→IFC no ejecuta el costeo. El catálogo de materiales y precios se "
            "consulta en la etapa separada de takeoff con reglas presupuestales; este informe aún "
            "no contiene sus partidas, cobertura de precios ni análisis de precios unitarios. "
            "El catálogo disponible corresponde a observaciones 2026; no se deben presentar como "
            "precios de mercado observados para 2027."
        ),
        "required_action": (
            "Ejecutar el takeoff con el ruleset presupuestal del proyecto. Revisar por partida el "
            "producto/unidad asociado, precio y observación de catálogo, desperdicio, componentes "
            "estimados y advertencias; completar cotizaciones solo donde el informe identifique "
            "precios no disponibles o supuestos que requieran validación."
        ),
        "responsible": "Presupuestista / compras",
    })
    gaps.append({
        "id": "PROFESSIONAL_COORDINATION_AND_APPROVAL",
        "severity": "BLOCKING",
        "status": "PENDING",
        "finding": (
            "La conversión automática no certifica coordinación BIM, normativa, constructibilidad "
            "ni aprobación profesional."
        ),
        "required_action": (
            "Completar revisión interdisciplinaria, resolver incidencias, validar requisitos "
            "locales aplicables y registrar aprobación del profesional responsable."
        ),
        "responsible": "Coordinador BIM y profesionales responsables",
    })

    return {
        "schema_version": "dxf-ifc-sanitation-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "overall_status": "INCOMPLETE_REVIEW_REQUIRED" if gaps else "REVIEW_REQUIRED",
        "contract_budget_eligibility": "NOT_READY",
        "preliminary_takeoff_eligibility": "AVAILABLE_FOR_REVIEW" if quantity_count else "NOT_AVAILABLE",
        "source": {
            "filename": preflight.get("source", {}).get("filename"),
            "sha256": preflight.get("source", {}).get("sha256"),
        },
        "generated": {
            "element_count": len(records),
            "category_counts": dict(sorted(categories.items())),
            "opening_counts": {
                "doors": ifc_classes["IfcDoor"],
                "windows": ifc_classes["IfcWindow"],
            },
            "mep_system_proposals": mep_system_proposals or [],
            "unit_decision": unit_decision,
            "roof_configuration": roof_configuration,
            "completed_or_proposed_items": completed,
        },
        "unresolved": {
            "gap_count": len(gaps),
            "gaps": gaps,
            "excluded_entity_count": excluded_count,
            "excluded_entity_reason_counts": excluded_reasons,
            "ambiguous_entity_count": ambiguous_count,
            "structural_evidence_status": structure_status,
            "mep_evidence_status": mep_status,
        },
        "decision": (
            "IFC preliminar para revisión. No usar para construcción ni presupuesto contractual. "
            "Las brechas bloqueantes deben cerrarse con documentación de diseño y aprobación "
            "profesional; no se inventaron rutas MEP, diseño estructural ni especificaciones."
        ),
    }
