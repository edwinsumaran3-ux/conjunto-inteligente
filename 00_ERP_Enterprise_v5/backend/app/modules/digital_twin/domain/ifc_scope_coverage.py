from __future__ import annotations

import re
import unicodedata
from typing import Any


_REQUIRED_MEP = {
    "water": {
        "label": "Agua potable y sanitaria",
        "terms": ("water", "agua", "plumbing", "hidrosanitario", "sanitario", "potable", "drain", "sewage"),
    },
    "gas": {
        "label": "Gas",
        "terms": ("gas", "combustible"),
    },
    "electrical": {
        "label": "Eléctrico e iluminación",
        "terms": ("electric", "electricidad", "electrico", "lighting", "iluminacion", "power", "cable"),
    },
    "hvac": {
        "label": "HVAC y ventilación",
        "terms": ("hvac", "airconditioning", "ventilation", "ventilacion", "climatizacion", "duct", "heating", "cooling"),
    },
    "fire": {
        "label": "Protección contra incendios",
        "terms": ("fire", "fireprotection", "incendio", "sprinkler", "rociador"),
    },
}


def _normalized(value: Any) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or "").casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", without_accents).strip()


def _system_discipline(system: Any) -> str | None:
    description = " ".join(
        str(getattr(system, attribute, "") or "")
        for attribute in ("Name", "LongName", "Description", "ObjectType", "PredefinedType")
    )
    normalized = _normalized(description).replace(" ", "")
    for discipline, requirement in _REQUIRED_MEP.items():
        if any(_normalized(term).replace(" ", "") in normalized for term in requirement["terms"]):
            return discipline
    return None


def _system_members(system: Any) -> list[Any]:
    members = []
    for relation in getattr(system, "IsGroupedBy", None) or []:
        members.extend(getattr(relation, "RelatedObjects", None) or [])
    return members


def _is_conceptual(system: Any) -> bool:
    description = _normalized(
        " ".join(
            str(getattr(system, attribute, "") or "")
            for attribute in ("Name", "Description", "ObjectType")
        )
    )
    if "conceptual" in description or "propuesta" in description:
        return True

    try:
        import ifcopenshell.util.element

        psets = ifcopenshell.util.element.get_psets(system)
    except (AttributeError, RuntimeError, TypeError):
        return False
    proposal = psets.get("Pset_BIMPro_ConceptualSystem", {})
    return str(proposal.get("Status", "")).upper() == "CONCEPTUAL_PENDING_REVIEW"


def build_ifc_scope_coverage(
    model: Any | None = None,
    features: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if model is None and features is None:
        raise ValueError("An IFC model or extracted feature inventory is required")
    if model is not None:
        doors = len(model.by_type("IfcDoor"))
        windows = len(model.by_type("IfcWindow"))
        source_systems = [
            *model.by_type("IfcDistributionSystem"),
            *model.by_type("IfcDistributionCircuit"),
        ]
    else:
        feature_counts: dict[str, int] = {}
        for feature in features or []:
            entity_class = str(feature.get("entity_class") or "").upper()
            feature_counts[entity_class] = feature_counts.get(entity_class, 0) + 1
        doors = feature_counts.get("IFCDOOR", 0)
        windows = feature_counts.get("IFCWINDOW", 0)
        source_systems = []
    openings = {
        "doors": {
            "label": "Puertas",
            "ifc_class": "IfcDoor",
            "element_count": doors,
            "status": "MODELED" if doors else "NOT_MODELED",
        },
        "windows": {
            "label": "Ventanas",
            "ifc_class": "IfcWindow",
            "element_count": windows,
            "status": "MODELED" if windows else "NOT_MODELED",
        },
    }

    systems: dict[str, dict[str, Any]] = {}
    for discipline, requirement in _REQUIRED_MEP.items():
        matches = [system for system in source_systems if _system_discipline(system) == discipline]
        conceptual = [system for system in matches if _is_conceptual(system)]
        modeled = [system for system in matches if system not in conceptual]
        members = {
            int(member.id()): member
            for system in matches
            for member in _system_members(system)
            if hasattr(member, "id")
        }
        if modeled and members:
            status = "MODELED_REQUIRES_REVIEW"
        elif conceptual:
            status = "CONCEPTUAL_ONLY"
        elif matches:
            status = "SYSTEM_WITHOUT_COMPONENTS"
        else:
            status = "NOT_MODELED"
        systems[discipline] = {
            "label": requirement["label"],
            "status": status,
            "system_count": len(matches),
            "modeled_system_count": len(modeled),
            "conceptual_system_count": len(conceptual),
            "component_count": len(members),
            "control_ready": False,
            "control_readiness_note": (
                "Requiere diseño aprobado, equipos conectados y puesta en servicio; "
                "la presencia del grupo IFC no habilita control operativo."
            ),
        }

    gaps = []
    for key, opening in openings.items():
        if opening["status"] != "MODELED":
            gaps.append(f"{key.upper()}_NOT_MODELED")
    for key, system in systems.items():
        if system["status"] != "MODELED_REQUIRES_REVIEW":
            gaps.append(f"{key.upper()}_SYSTEM_NOT_MODELED")

    has_conceptual_system = any(
        system["conceptual_system_count"] for system in systems.values()
    )
    return {
        "schema_version": "ifc-scope-coverage-v1",
        "profile": (
            "RESIDENTIAL_COLOMBIA_CONCEPTUAL"
            if has_conceptual_system else "IFC_MODEL_SCOPE"
        ),
        "openings": openings,
        "systems": systems,
        "scope_complete": not gaps,
        "control_ready": False,
        "gaps": gaps,
    }
