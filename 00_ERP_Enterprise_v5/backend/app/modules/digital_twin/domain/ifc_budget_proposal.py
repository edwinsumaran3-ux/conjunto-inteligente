"""Traceable preliminary cost proposal from available IFC quantities and catalog prices."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from decimal import Decimal
from pathlib import Path
from typing import Any

from .ifc_scope_coverage import build_ifc_scope_coverage


_CURRENCY = {"CO": "COP", "PE": "PEN"}
_UNIT_ALIASES = {
    "m": "m",
    "metro": "m",
    "metros": "m",
    "m2": "m2",
    "m²": "m2",
    "m3": "m3",
    "m³": "m3",
    "kg": "kg",
    "kilogramo": "kg",
    "kilogramos": "kg",
    "un": "count",
    "und": "count",
    "unidad": "count",
    "unidades": "count",
    "count": "count",
}


def _normalized_name(value: Any) -> str:
    decomposed = unicodedata.normalize("NFKD", str(value or "").casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", without_accents).strip()


def _canonical_unit(value: Any) -> str | None:
    normalized = str(value or "").strip().casefold().replace(" ", "")
    return _UNIT_ALIASES.get(normalized)


def _material_names(model: Any) -> dict[int, list[str]]:
    import ifcopenshell.util.element

    names: dict[int, list[str]] = {}
    for product in model.by_type("IfcProduct"):
        materials = ifcopenshell.util.element.get_materials(product) or []
        names[int(product.id())] = sorted({
            str(material.Name).strip()
            for material in materials
            if getattr(material, "Name", None) and str(material.Name).strip()
        })
    return names


def build_ifc_budget_proposal(
    ifc_path: str | Path,
    quantities: list[dict[str, Any]],
    catalog: dict[str, dict[str, Any]],
    country_code: str,
) -> dict[str, Any]:
    """Price only exact material/name and compatible-unit matches; leave the rest unpriced."""
    import ifcopenshell

    if country_code not in _CURRENCY:
        raise ValueError(f"Unsupported budget country: {country_code}")
    model = ifcopenshell.open(str(ifc_path))
    scope_coverage = build_ifc_scope_coverage(model)
    materials_by_id = _material_names(model)
    products_by_id = {
        int(product.id()): product
        for product in model.by_type("IfcProduct")
    }

    catalog_by_name: dict[str, list[dict[str, Any]]] = {}
    for product in catalog.values():
        name = _normalized_name(product.get("name"))
        if name:
            catalog_by_name.setdefault(name, []).append(product)

    grouped: dict[int, list[dict[str, Any]]] = {}
    for quantity in quantities:
        express_id = int(quantity["express_id"])
        grouped.setdefault(express_id, []).append(quantity)

    lines: list[dict[str, Any]] = []
    alerts: list[dict[str, str]] = []
    for express_id, element_quantities in sorted(grouped.items()):
        element = products_by_id.get(express_id)
        if element is None:
            alerts.append({"code": "ifc_quantity_element_missing", "detail": str(express_id)})
            continue
        import ifcopenshell.util.element
        psets = ifcopenshell.util.element.get_psets(element)
        source_pset = psets.get("BIMPro_Source") or {}
        budget_eligibility = str(source_pset.get("BudgetEligibility") or "ELIGIBLE").upper()
        review_flag = source_pset.get("RequiresProfessionalReview", False)
        requires_review = review_flag is True or str(review_flag).strip().casefold() in {"true", "1", "yes"}
        excluded_pending_review = budget_eligibility != "ELIGIBLE" or requires_review
        material_names = materials_by_id.get(express_id, [])
        names = material_names or ([str(element.Name)] if element.Name else [])
        candidates: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for quantity in (() if excluded_pending_review else element_quantities):
            unit_key = _canonical_unit(quantity.get("unit"))
            if unit_key is None:
                continue
            for name in names:
                for catalog_product in catalog_by_name.get(_normalized_name(name), []):
                    if _canonical_unit(catalog_product.get("unit")) == unit_key:
                        candidates.append((quantity, catalog_product))

        chosen: dict[int, dict[str, Any]] = {}
        ambiguous = len(candidates) > 1
        if len(candidates) == 1:
            quantity, product = candidates[0]
            chosen[id(quantity)] = product
        elif ambiguous:
            alerts.append({
                "code": "ifc_price_basis_ambiguous",
                "detail": f"ExpressID {express_id} tiene varias cantidades compatibles con materiales del catálogo; se dejan sin precio para evitar duplicar costos.",
            })

        for quantity in sorted(
            element_quantities,
            key=lambda row: (str(row.get("quantity_code")), str(row.get("unit"))),
        ):
            value = Decimal(str(quantity["value"]))
            if not value.is_finite() or value < 0:
                alerts.append({
                    "code": "invalid_ifc_quantity_for_budget",
                    "detail": f"ExpressID {express_id} · {quantity.get('quantity_code')}",
                })
                continue
            if value == 0:
                continue
            catalog_product = chosen.get(id(quantity))
            code = (
                str(catalog_product.get("code"))
                if catalog_product
                else f"IFC-{str(quantity['entity_class']).upper()}-{str(quantity['quantity_code']).upper()}"
            )[:100]
            priced = catalog_product is not None
            unit_price = (
                Decimal(str(catalog_product["average"]))
                if priced and catalog_product.get("average") is not None
                else Decimal(str(catalog_product["unit_price"]))
                if priced and catalog_product.get("unit_price") is not None
                else None
            )
            minimum = (
                Decimal(str(catalog_product.get("minimum", unit_price)))
                if priced and (catalog_product.get("minimum") is not None or unit_price is not None)
                else None
            )
            average = unit_price
            maximum = (
                Decimal(str(catalog_product.get("maximum", unit_price)))
                if priced and (catalog_product.get("maximum") is not None or unit_price is not None)
                else None
            )
            if any(price is not None and (not price.is_finite() or price < 0) for price in (minimum, average, maximum)):
                raise ValueError(f"Catalog price is invalid for {code}")
            has_price = all(price is not None for price in (minimum, average, maximum))
            price_source = "CATALOG" if has_price else "NO_PRICE"
            product_name = (
                str(catalog_product.get("name"))
                if catalog_product
                else str(element.Name or element.is_a())
            )
            line_number = len(lines) + 1
            line_type = (
                "IFC quantity - excluded pending review"
                if excluded_pending_review else "Material" if has_price else "IFC quantity"
            )
            notes = (
                f"Excluida del costo directo: BudgetEligibility={budget_eligibility}; requiere aprobación/revisión profesional. Se conserva la cantidad en el borrador."
                if excluded_pending_review else
                catalog_product.get("notes")
                if has_price
                else "No se encontró coincidencia exacta de nombre/material y unidad con precio en el catálogo local."
            )
            if ambiguous:
                notes = "Base de precio ambigua: varias cantidades/materiales compatibles; costo omitido para evitar doble conteo."
            lines.append({
                "line_number": line_number,
                "chapter": str(quantity["entity_class"]),
                "item": str(element.Name or f"{element.is_a()} #{express_id}"),
                "code": code,
                "product": product_name,
                "brand": catalog_product.get("brand_reference") if catalog_product else None,
                "category": catalog_product.get("category", "") if catalog_product else "Pendiente de clasificar",
                "line_type": line_type,
                "quantity_status": "IFC_QTO" if quantity.get("method") == "qto_ifc" else "DERIVED_GEOMETRY",
                "price_source": price_source,
                "country_code": country_code,
                "currency": _CURRENCY[country_code],
                "unit": str(quantity["unit"]),
                "work_quantity": value,
                "waste_fraction": Decimal("0"),
                "rounding": "no_rounding",
                "purchase_quantity": value,
                "unit_price_min": minimum if has_price else None,
                "unit_price_average": average if has_price else None,
                "unit_price_max": maximum if has_price else None,
                "subtotal_min": value * minimum if has_price else None,
                "subtotal_average": value * average if has_price else None,
                "subtotal_max": value * maximum if has_price else None,
                "rule_expression": (
                    f"Cantidad IFC {quantity.get('method')} · {quantity.get('quantity_code')}; "
                    "sin receta constructiva ni desperdicio añadido."
                ),
                "source_global_ids": [str(quantity["global_id"])] if quantity.get("global_id") else [],
                "price_observation_id": catalog_product.get("price_observation_id") if has_price else None,
                "price_source_name": catalog_product.get("source_name") if has_price else None,
                "price_source_reference": catalog_product.get("source_reference") if has_price else None,
                "price_observed_on": catalog_product.get("observed_on") if has_price else None,
                "tax_treatment": catalog_product.get("tax_treatment", "UNKNOWN") if has_price else "UNKNOWN",
                "price_notes": notes,
            })

    priced_lines = [line for line in lines if line["price_source"] == "CATALOG"]
    unpriced_lines = [line for line in lines if line["price_source"] == "NO_PRICE"]
    totals = {
        key: sum((line[f"subtotal_{key}"] or Decimal("0") for line in priced_lines), Decimal("0"))
        for key in ("min", "average", "max")
    }
    summary = {
        "ruleset_status": "proposed",
        "proposal_type": "IFC_QUANTITY_CATALOG_MATCH",
        "country_code": country_code,
        "currency": _CURRENCY[country_code],
        "priced_lines": len(priced_lines),
        "unpriced_lines": len(unpriced_lines),
        "excluded_pending_review_lines": sum(
            1 for line in lines if line["line_type"] == "IFC quantity - excluded pending review"
        ),
        "quantity_lines": len(lines),
        "priced_subtotal_min": totals["min"],
        "priced_subtotal_average": totals["average"],
        "priced_subtotal_max": totals["max"],
        "total_is_partial": bool(unpriced_lines),
        "direct_cost_only": True,
        "taxes_and_indirect_costs": "NOT_INCLUDED",
        "scope_complete": False,
        "scope_gaps": [
            "IFC no demuestra integridad del alcance de construcción",
            *scope_coverage["gaps"],
        ],
        "scope_coverage": scope_coverage,
        "disclaimer": (
            "Propuesta parcial basada en cantidades IFC y coincidencias exactas con precios del catálogo. "
            "No incluye partidas no modeladas, mano de obra, equipos, impuestos ni costos indirectos; "
            "no es cotización contractual ni diseño estructural."
        ),
    }
    if not lines:
        alerts.append({
            "code": "ifc_quantities_unavailable_for_budget",
            "detail": "El IFC no aportó cantidades Qto o geométricas utilizables; no se generó costo.",
        })
    if unpriced_lines:
        alerts.append({
            "code": "catalog_prices_missing",
            "detail": f"{len(unpriced_lines)} líneas no tienen una coincidencia exacta de precio y unidad.",
        })
    for gap in scope_coverage["gaps"]:
        alerts.append({
            "code": f"ifc_scope_{gap.lower()}",
            "detail": f"Brecha de alcance IFC: {gap}.",
        })
    output = {"lines": lines, "summary": summary, "alerts": alerts}
    output["output_sha256"] = hashlib.sha256(
        json.dumps(output, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()
    return output
