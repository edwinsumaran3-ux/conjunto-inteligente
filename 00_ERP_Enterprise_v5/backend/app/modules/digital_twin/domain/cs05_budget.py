"""Proposed CS-05 diagnostic recipes; quantities and prices remain unapproved."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import yaml

from .ifc_scope_coverage import build_ifc_scope_coverage

_RULESET_DIR = Path(__file__).resolve().parents[1] / "rulesets"
_RULESET_PATH = _RULESET_DIR / "cs05-diagnostic-v1.yml"
_COMPLEMENTS_PATH = _RULESET_DIR / "cs05-complementary-prices-v1.csv"
_MASTER_PRICE_BOOK_PATH = _RULESET_DIR / "cs05-master-price-book-v1.csv"
_MASTER_PRICE_BOOK_NAME = "Maestro-SAP-Obra-CS05.xlsx"
_CONTINUOUS_UNITS = {"m²", "m³", "kg", "Metro", "Litro", "ml", "m"}
_FEATURE_TYPES = {
    "IFCWALL", "IFCSLAB", "IFCCOLUMN", "IFCSPACE", "IFCDOOR", "IFCWINDOW",
    "IFCBEAM", "IFCSTAIR", "IFCSANITARYTERMINAL", "IFCFURNITURE", "IFCROOF",
}


def load_cs05_ruleset(country_code: str = "CO") -> dict[str, Any]:
    if country_code not in {"CO", "PE"}:
        raise ValueError(f"Unsupported CS-05 diagnostic country: {country_code}")
    with _RULESET_PATH.open("r", encoding="utf-8") as file:
        ruleset = yaml.safe_load(file)
    if not isinstance(ruleset, dict) or ruleset.get("version") != "cs05-diagnostic-v1":
        raise ValueError("CS-05 ruleset is missing or has an unsupported version")
    if country_code == "PE":
        def map_codes(value: Any) -> Any:
            if isinstance(value, str) and value.startswith("CO-"):
                return f"PE-{value[3:]}"
            if isinstance(value, list):
                return [map_codes(item) for item in value]
            if isinstance(value, dict):
                return {key: map_codes(item) for key, item in value.items()}
            return value

        ruleset = map_codes(ruleset)
        ruleset["version"] = "cs05-diagnostic-v1-pe"
        ruleset["jurisdiction"] = "PE"
        ruleset["currency"] = "PEN"
        ruleset["tax"]["iva_rate"] = 0
        ruleset["tax"]["tax_label"] = "IGV no incluido"
        ruleset["aiu"] = {
            "administration_rate": 0,
            "contingency_rate": 0,
            "profit_rate": 0,
            "iva_on_profit_only": False,
        }
    return ruleset


def _one_side_area(vertices: tuple[float, ...], faces: Any) -> float:
    """Área de una sola cara (la superior) de un faldón, sin intradós ni cantos."""
    upward = downward = 0.0
    for offset in range(0, len(faces), 3):
        a, b, c = (vertices[3 * int(i):3 * int(i) + 3] for i in faces[offset:offset + 3])
        u = [b[k] - a[k] for k in range(3)]
        v = [c[k] - a[k] for k in range(3)]
        normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        area = math.hypot(*normal) / 2
        # Los cantos verticales tienen normal horizontal y no cuentan.
        if area and normal[2] / (2 * area) > 0.1:
            upward += area
        elif area and normal[2] / (2 * area) < -0.1:
            downward += area
    return max(upward, downward)


def extract_cs05_features(ifc_path: str | Path) -> list[dict[str, Any]]:
    import ifcopenshell
    import ifcopenshell.geom
    import ifcopenshell.util.element
    import ifcopenshell.util.shape
    import ifcopenshell.util.unit

    model = ifcopenshell.open(str(ifc_path))
    length_scale = Decimal(str(ifcopenshell.util.unit.calculate_unit_scale(model, "LENGTHUNIT")))
    products = [
        product for product in model.by_type("IfcProduct")
        if product.is_a().upper() in _FEATURE_TYPES and product.Representation
    ]
    storeys = sorted(
        (float(storey.Elevation or 0.0) * float(length_scale), storey.Name or "")
        for storey in model.by_type("IfcBuildingStorey")
    )
    storey_elevations = {name: elevation for elevation, name in storeys}
    settings = ifcopenshell.geom.settings()
    iterator = ifcopenshell.geom.iterator(
        settings, model, max(1, min(4, os.cpu_count() or 1)), include=products,
    )
    if not iterator.initialize():
        raise ValueError("CS-05 geometry iterator returned no elements")

    features: list[dict[str, Any]] = []
    while True:
        shape = iterator.get()
        product = model.by_id(int(shape.id))
        if product is None or product.is_a().upper() not in _FEATURE_TYPES:
            if not iterator.next():
                break
            continue
        # IfcOpenShell geometry is SI by default; only raw IFC attributes use length_scale.
        vertices = tuple(float(value) for value in shape.geometry.verts)
        if len(vertices) < 9 or len(vertices) % 3:
            raise ValueError(f"Element {product.GlobalId} has invalid geometry vertices")
        xs, ys, zs = vertices[0::3], vertices[1::3], vertices[2::3]
        minimum = (min(xs), min(ys), min(zs))
        maximum = (max(xs), max(ys), max(zs))
        dimensions = tuple(maximum[index] - minimum[index] for index in range(3))
        footprint_area = float(ifcopenshell.util.shape.get_footprint_area(shape.geometry))
        footprint_perimeter = float(ifcopenshell.util.shape.get_footprint_perimeter(shape.geometry))
        volume = float(ifcopenshell.util.shape.get_volume(shape.geometry))
        container = ifcopenshell.util.element.get_container(product)
        if container is not None and container.is_a("IfcBuildingStorey"):
            storey_name = container.Name or ""
        else:
            storey_name = storeys[0][1] if storeys else ""
            for elevation, name in storeys:
                if minimum[2] >= elevation - 0.01:
                    storey_name = name
        materials = ifcopenshell.util.element.get_materials(product) or []
        psets = ifcopenshell.util.element.get_psets(product)
        source_data = psets.get("BIMPro_Source") or {}
        qto_data = psets.get("Qto_BIMPro") or {}
        position = ""
        if product.is_a("IfcWall"):
            is_external = (psets.get("Pset_WallCommon") or {}).get("IsExternal")
            if is_external is True or is_external == 1:
                position = "exterior"
            elif is_external is False or is_external == 0:
                position = "interior"
        features.append({
            "global_id": product.GlobalId,
            "express_id": int(product.id()),
            "entity_class": product.is_a(),
            "name": product.Name or "",
            "storey": storey_name,
            "storey_elevation_m": storey_elevations.get(storey_name),
            "material": materials[0].Name if materials and materials[0].Name else "",
            "position": position,
            "x_min": minimum[0],
            "x_max": maximum[0],
            "y_min": minimum[1],
            "y_max": maximum[1],
            "z_min": minimum[2],
            "z_max": maximum[2],
            "dx": dimensions[0],
            "dy": dimensions[1],
            "height": dimensions[2],
            "length": max(dimensions[0], dimensions[1]),
            "footprint_area": footprint_area,
            "footprint_perimeter": footprint_perimeter,
            "surface_area": float(ifcopenshell.util.shape.get_area(shape.geometry)),
            "top_area": (
                _one_side_area(vertices, shape.geometry.faces)
                if product.is_a("IfcRoof") else None
            ),
            "volume": volume,
            "qto_length": qto_data.get("Length"),
            "qto_area": qto_data.get("Area"),
            "qto_volume": qto_data.get("Volume"),
            "source_origin": source_data.get("Origin", ""),
            "source_dxf_layer": source_data.get("CapaDXFOriginal") or source_data.get("CapaDXF", ""),
            "source_dxf_handle": source_data.get("Handle", ""),
            "source_dxf_entity": source_data.get("DXFEntity", ""),
            "classification_status": source_data.get("ClassificationStatus", ""),
            "geometry_status": source_data.get("GeometryStatus", "IFC_GEOMETRY"),
            "dimension_status": source_data.get("DimensionStatus", ""),
            "budget_eligibility": source_data.get("BudgetEligibility", "REQUIRES_REVIEW"),
            "requires_professional_review": source_data.get("RequiresProfessionalReview", True),
        })
        if not iterator.next():
            break
    walls = [product for product in products if product.is_a("IfcWall")]
    gross_geometry: dict[int, dict[str, float]] = {}
    if walls:
        gross_settings = ifcopenshell.geom.settings()
        gross_settings.set("disable-opening-subtractions", True)
        gross_iterator = ifcopenshell.geom.iterator(
            gross_settings, model, max(1, min(4, os.cpu_count() or 1)), include=walls,
        )
        if not gross_iterator.initialize():
            raise ValueError("CS-05 gross-wall geometry iterator returned no elements")
        while True:
            shape = gross_iterator.get()
            express_id = int(shape.id)
            gross_geometry[express_id] = {
                "volume": float(ifcopenshell.util.shape.get_volume(shape.geometry)),
                "footprint_area": float(ifcopenshell.util.shape.get_footprint_area(shape.geometry)),
                "footprint_perimeter": float(ifcopenshell.util.shape.get_footprint_perimeter(shape.geometry)),
            }
            if not gross_iterator.next():
                break
        missing_gross = sorted(int(wall.id()) for wall in walls if int(wall.id()) not in gross_geometry)
        if missing_gross:
            raise ValueError(f"Gross geometry was not returned for IFC walls {missing_gross[:10]}")
        for feature in features:
            if feature["entity_class"].upper() == "IFCWALL":
                feature.update({
                    "gross_volume": gross_geometry[feature["express_id"]]["volume"],
                    "gross_footprint_area": gross_geometry[feature["express_id"]]["footprint_area"],
                    "gross_footprint_perimeter": gross_geometry[feature["express_id"]]["footprint_perimeter"],
                })
    return sorted(features, key=lambda row: (row["global_id"] or "", row["express_id"]))


def extract_cs05_inventory(
    ifc_path: str | Path,
    budget_source_ids: set[str],
) -> dict[str, Any]:
    import ifcopenshell
    import ifcopenshell.util.element
    import ifcopenshell.util.unit

    model = ifcopenshell.open(str(ifc_path))
    ignored_classes = {
        "IFCBUILDING", "IFCBUILDINGSTOREY", "IFCFEATUREELEMENTSUBTRACTION",
        "IFCGRID", "IFCOPENINGELEMENT", "IFCPROJECT", "IFCSITE",
        "IFCSPACE", "IFCSPATIALZONE",
    }
    excluded_counts: dict[tuple[str, str, str], int] = {}
    for product in model.by_type("IfcProduct"):
        entity_class = product.is_a()
        if entity_class.upper() in ignored_classes or not product.Representation:
            continue
        if product.GlobalId and product.GlobalId in budget_source_ids:
            continue
        container = ifcopenshell.util.element.get_container(product)
        storey = container.Name or "" if container and container.is_a("IfcBuildingStorey") else ""
        key = (entity_class, product.Name or "", storey)
        excluded_counts[key] = excluded_counts.get(key, 0) + 1
    excluded = [
        {
            "entity_class": entity_class,
            "name": name,
            "storey": storey,
            "count": count,
        }
        for (entity_class, name, storey), count in sorted(excluded_counts.items())
    ]
    spaces_without_geometry = []
    for space in model.by_type("IfcSpace"):
        if space.Representation:
            continue
        container = ifcopenshell.util.element.get_container(space)
        if container is None:
            for relation in space.Decomposes or []:
                parent = relation.RelatingObject
                if parent.is_a("IfcBuildingStorey"):
                    container = parent
                    break
        spaces_without_geometry.append({
            "global_id": space.GlobalId,
            "name": space.Name or "",
            "storey": container.Name or "" if container and container.is_a("IfcBuildingStorey") else "",
            "geometry_missing": True,
        })
    projects = model.by_type("IfcProject")
    project = projects[0] if projects else None
    units = []
    if project and project.UnitsInContext:
        units = [
            {
                "unit_type": str(unit.UnitType),
                "name": str(getattr(unit, "Name", "")),
                "prefix": str(getattr(unit, "Prefix", "") or ""),
            }
            for unit in project.UnitsInContext.Units
        ]
    return {
        "features": extract_cs05_features(ifc_path),
        "excluded": excluded,
        "spaces_without_geometry": spaces_without_geometry,
        "project": {
            "name": project.Name or "" if project else "",
            "global_id": project.GlobalId or "" if project else "",
            "schema": model.schema,
            "units": units,
            "storeys": [
                {"name": storey.Name or "", "elevation_m": float(storey.Elevation or 0) * float(
                    ifcopenshell.util.unit.calculate_unit_scale(model, "LENGTHUNIT")
                )}
                for storey in model.by_type("IfcBuildingStorey")
            ],
        },
    }


def _decimal(value: Any) -> Decimal:
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("CS-05 quantity or price must be finite")
    return result


def _round_purchase(quantity: Decimal, waste: Decimal, unit: str) -> Decimal:
    amount = quantity * (Decimal("1") + waste)
    if unit in _CONTINUOUS_UNITS:
        return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return amount.quantize(Decimal("1"), rounding=ROUND_CEILING)


def load_cs05_master_catalog(country_code: str = "CO") -> dict[str, dict[str, Any]]:
    if country_code not in {"CO", "PE"}:
        raise ValueError(f"Unsupported catalog country: {country_code}")
    if country_code == "PE":
        return {}
    with _MASTER_PRICE_BOOK_PATH.open("r", encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file)
        return {
            row["code"]: {
                "country_code": "CO",
                "code": row["code"],
                "name": row["name"],
                "category": row["line_type"],
                "unit": row["unit"],
                "line_type": row["line_type"],
                "minimum": _decimal(row["minimum"]),
                "average": _decimal(row["average"]),
                "maximum": _decimal(row["maximum"]),
                "currency": "COP",
                "source_name": _MASTER_PRICE_BOOK_NAME,
                "source_reference": f"Hoja PRECIOS · {row['source']}",
                "tax_treatment": "INCLUDED" if row["source"] == "USUARIO" else "UNKNOWN",
                "notes": (
                    "Rango suministrado por el usuario antes de IVA, cargado con IVA del 19 % incluido; "
                    "promedio tomado como punto medio. Confirmar con proveedor antes de contratar."
                    if row["source"] == "USUARIO" else
                    "Precio importado del maestro suministrado. No declara fecha de cotización "
                    "ni tratamiento de IVA; confirmar con proveedor antes de contratar."
                ),
            }
            for row in rows
            if row["source"] in {"CATÁLOGO", "USUARIO"} and row["price_status"] == "PRICED"
        }


def _load_complements(country_code: str = "CO") -> dict[str, dict[str, Any]]:
    if country_code not in {"CO", "PE"}:
        raise ValueError(f"Unsupported complement country: {country_code}")
    with _COMPLEMENTS_PATH.open("r", encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file)
        complements = {
            row["clave"]: {
                "name": row["descripcion"],
                "unit": row["unidad"],
                "minimum": _decimal(row["min"]),
                "average": _decimal(row["prom"]),
                "maximum": _decimal(row["max"]),
                "line_type": row["tipo"],
                "source": "ESTIMATED",
                "source_name": row["fuente"],
                "notes": row["nota"],
            }
            for row in rows
        }
    if country_code == "CO":
        with _MASTER_PRICE_BOOK_PATH.open("r", encoding="utf-8-sig", newline="") as file:
            for row in csv.DictReader(file):
                if row["source"] in {"CATÁLOGO", "USUARIO"} or row["price_status"] != "PRICED":
                    continue
                complements[row["code"]] = {
                    "name": row["name"],
                    "unit": row["unit"],
                    "minimum": _decimal(row["minimum"]),
                    "average": _decimal(row["average"]),
                    "maximum": _decimal(row["maximum"]),
                    "line_type": row["line_type"],
                    "source": "ESTIMATED",
                    "source_name": _MASTER_PRICE_BOOK_NAME,
                    "source_reference": f"Hoja PRECIOS · {row['source']}",
                    "notes": (
                        "Precio estimado importado del maestro suministrado; no es una cotización. "
                        "Confirmar cantidades, alcance y precio con proveedor."
                    ),
                }
    if country_code == "PE":
        return {
            code: {
                **product,
                "minimum": None,
                "average": None,
                "maximum": None,
                "currency": "PEN",
                "source_name": "Precio peruano pendiente",
                "notes": "No se reutiliza el precio colombiano en COP; falta cotización en PEN.",
            }
            for code, product in complements.items()
        }
    return complements


class _BudgetBuilder:
    def __init__(
        self,
        catalog: dict[str, dict[str, Any]],
        complements: dict[str, dict[str, Any]],
        waste: dict[str, Any],
        country_code: str = "CO",
    ) -> None:
        if country_code not in {"CO", "PE"}:
            raise ValueError(f"Unsupported budget country: {country_code}")
        self.catalog = catalog
        self.complements = complements
        self.waste = waste
        self.country_code = country_code
        self.lines: list[dict[str, Any]] = []
        self.alerts: list[dict[str, str]] = []

    def add(
        self,
        chapter: str,
        item: str,
        code: str,
        quantity: Any,
        rule: str,
        waste_key: str | None = None,
        source_ids: list[str] | None = None,
        quantity_status: str = "DERIVED_WITH_ASSUMPTIONS",
        missing_product_name: str | None = None,
        missing_unit: str = "",
    ) -> None:
        amount = _decimal(quantity)
        if amount <= 0:
            return
        if code.startswith("REF-") or (code in self.complements and code not in self.catalog):
            product = self.complements.get(code)
            if product is None:
                raise ValueError(f"CS-05 complementary price {code} is not defined")
            price_source = str(product.get("source", "ESTIMATED"))
            price_id = None
        else:
            catalog_code = (
                f"PE-{code[3:]}"
                if self.country_code == "PE" and code.startswith("CO-")
                else code
            )
            product = self.catalog.get(catalog_code)
            code = catalog_code
            price_source = "CATALOG"
            price_id = (product or {}).get("price_observation_id")
            if product is not None:
                product.setdefault("line_type", "Material")
        if product is None:
            product = {
                "name": missing_product_name or code,
                "unit": missing_unit,
                "line_type": "Material",
                "minimum": None,
                "average": None,
                "maximum": None,
                "source_name": "NO_PRICE",
                "notes": "Catalog code or observation missing",
            }
            self.alerts.append({"code": "catalog_price_missing", "detail": code})
        waste = _decimal(self.waste.get(waste_key, 0) if waste_key else 0)
        purchase = _round_purchase(amount, waste, str(product["unit"]))
        minimum_value = product.get("minimum")
        average_value = product.get("average")
        maximum_value = product.get("maximum")
        priced = all(value is not None for value in (minimum_value, average_value, maximum_value))
        minimum = _decimal(minimum_value) if minimum_value is not None else None
        average = _decimal(average_value) if average_value is not None else None
        maximum = _decimal(maximum_value) if maximum_value is not None else None
        self.lines.append({
            "line_number": len(self.lines) + 1,
            "chapter": chapter,
            "item": item,
            "code": code,
            "product": product["name"],
            "brand": product.get("brand_reference"),
            "category": product.get("category", "Complemento" if code.startswith("REF-") else ""),
            "line_type": product["line_type"],
            "quantity_status": quantity_status,
            "price_source": price_source if priced else "NO_PRICE",
            "country_code": product.get("country_code", self.country_code),
            "currency": product.get("currency", "PEN" if self.country_code == "PE" else "COP"),
            "unit": product["unit"],
            "work_quantity": amount,
            "waste_fraction": waste,
            "rounding": "2 decimals" if product["unit"] in _CONTINUOUS_UNITS else "ceil integer",
            "purchase_quantity": purchase,
            "unit_price_min": minimum,
            "unit_price_average": average,
            "unit_price_max": maximum,
            "subtotal_min": purchase * minimum if priced else None,
            "subtotal_average": purchase * average if priced else None,
            "subtotal_max": purchase * maximum if priced else None,
            "rule_expression": rule,
            "source_global_ids": sorted(set(source_ids or [])),
            "price_observation_id": price_id,
            "price_source_name": product.get("source_name"),
            "price_source_reference": product.get("source_reference"),
            "price_observed_on": product.get("observed_on"),
            "tax_treatment": product.get("tax_treatment", "UNKNOWN"),
            "price_notes": product.get("notes"),
        })


def _sum(rows: list[dict[str, Any]], key: str) -> Decimal:
    return sum((_decimal(row.get(key) or 0) for row in rows), Decimal("0"))


def _ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["global_id"] for row in rows if row.get("global_id")]


def _contains(value: Any, text: str) -> bool:
    return text.casefold() in str(value or "").casefold()


def _parse_lot_dimensions(site_name: str) -> tuple[Decimal, Decimal] | None:
    number = r"\d+(?:[.,]\d+)?"
    match = re.search(rf"({number})\s*(?:m)?\s*[x×]\s*({number})\s*m?", site_name, re.IGNORECASE)
    if not match:
        return None
    dimensions = tuple(Decimal(value.replace(",", ".")) for value in match.groups())
    return dimensions if all(value > 0 for value in dimensions) else None


def _declared_site_lot(ifc_path: str | Path) -> tuple[Decimal, str] | None:
    path = Path(ifc_path)
    if not path.is_file():
        return None

    import ifcopenshell

    model = ifcopenshell.open(str(path))
    for site in model.by_type("IfcSite"):
        site_name = site.Name or ""
        dimensions = _parse_lot_dimensions(site_name)
        if dimensions:
            length, width = dimensions
            return length * width, site_name
    return None


def calculate_cs05_budget(
    ifc_path: str | Path,
    catalog: dict[str, dict[str, Any]],
    *,
    features: list[dict[str, Any]] | None = None,
    country_code: str = "CO",
) -> dict[str, Any]:
    ruleset = load_cs05_ruleset(country_code)
    complements = _load_complements(country_code)
    ruleset_sha256 = hashlib.sha256(
        json.dumps(
            {"ruleset": ruleset, "complements": complements},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    config = ruleset["assumptions"]
    if features is None:
        features = extract_cs05_features(ifc_path)
    declared_site_lot = _declared_site_lot(ifc_path)
    by_type = {
        entity_type: [row for row in features if row["entity_class"].upper() == entity_type]
        for entity_type in _FEATURE_TYPES
    }
    walls = by_type["IFCWALL"]
    all_slabs = by_type["IFCSLAB"]
    architectural_slabs = [
        row for row in all_slabs
        if str(row.get("source_dxf_layer") or "").strip().upper() == "ARQ_PLACAS"
    ]
    if architectural_slabs:
        architectural_ids = {id(row) for row in architectural_slabs}
        structural_storeys = {
            str(row.get("storey") or "")
            for row in all_slabs
            if id(row) not in architectural_ids
        }
        slabs = [
            row for row in all_slabs
            if id(row) not in architectural_ids
            or str(row.get("storey") or "") not in structural_storeys
        ]
    else:
        slabs = all_slabs
    columns = by_type["IFCCOLUMN"]
    beams = by_type["IFCBEAM"]
    roofs = by_type["IFCROOF"]
    spaces = by_type["IFCSPACE"]
    doors = by_type["IFCDOOR"]
    windows = by_type["IFCWINDOW"]
    stairs = by_type["IFCSTAIR"]
    sanitary = by_type["IFCSANITARYTERMINAL"]
    furniture = by_type["IFCFURNITURE"]
    waste = config["waste_fraction"]
    builder = _BudgetBuilder(catalog, complements, waste, country_code)
    builder.alerts.extend([
        {
            "code": "ifc_qto_absent",
            "detail": "El IFC fuente no declara Qto/Pset de cantidades; las bases de cantidades provienen de geometría.",
        },
        {
            "code": "foundation_and_mep_parametric",
            "detail": "Cimentación e instalaciones hidrosanitarias/eléctricas no modeladas; se valoran con reglas paramétricas propuestas.",
        },
        {
            "code": "construction_system_assumed",
            "detail": "Tipología de mampostería, refuerzo, concreto y losa supuestos; no hay planos estructurales para validar.",
        },
        {
            "code": "interior_exterior_heuristic",
            "detail": "Clasificación interior/exterior de muros inferida por posición; revisar con planos y profesional.",
        },
        {
            "code": "exterior_slab_double_count_risk",
            "detail": "Verificar si IfcSlab Piso exterior cubre el lote o se solapa con otros pisos/firmes.",
        },
        {
            "code": "estimated_prices_require_quotes",
            "detail": "Los precios complementarios son ESTIMADOS, no cotizaciones de proveedores.",
        },
        {
            "code": "no_observed_2027_prices",
            "detail": "El catálogo importado corresponde a 2026; no se han observado precios 2027 ni se proyectan automáticamente.",
        },
    ])
    if country_code == "PE":
        builder.alerts.extend([
            {
                "code": "peru_ruleset_requires_local_review",
                "detail": "Las recetas geométricas CS-05 se presentan como propuesta de metrados y no como normativa peruana validada.",
            },
            {
                "code": "peru_tax_and_indirect_costs_not_applied",
                "detail": "El IGV y los costos indirectos no se calculan hasta contar con reglas peruanas verificadas; los escenarios muestran costo directo.",
            },
        ])

    for wall in walls:
        gross_perimeter = wall["gross_footprint_perimeter"]
        gross_area = wall["gross_footprint_area"]
        thickness = max(0.10, round(round((2 * gross_area / gross_perimeter) / 0.05) * 0.05, 2)) if gross_perimeter else 0.10
        wall["thickness"] = thickness
        wall["net_area"] = wall["volume"] / thickness
        if _contains(wall["name"], "pretil"):
            wall["position"] = "pretil"
        else:
            same_level = [item for item in walls if item["storey"] == wall["storey"]]
            if same_level:
                x0 = min(item["x_min"] for item in same_level)
                x1 = max(item["x_max"] for item in same_level)
                y0 = min(item["y_min"] for item in same_level)
                y1 = max(item["y_max"] for item in same_level)
                horizontal = wall["dx"] > wall["dy"]
                edge = (
                    abs(wall["y_min"] - y0) < 0.30 or abs(wall["y_max"] - y1) < 0.30
                    if horizontal else
                    abs(wall["x_min"] - x0) < 0.30 or abs(wall["x_max"] - x1) < 0.30
                )
                wall["position"] = "exterior" if edge else "interior"
            else:
                wall["position"] = "interior"

    if not any(row["storey"] for row in features):
        raise ValueError("CS-05 rules require recognizable IFC storeys")
    ground_walls = [row for row in walls if _contains(row["storey"], "planta baja")]
    if not ground_walls:
        builder.alerts.append({"code": "ground_level_not_found", "detail": "No IFC storey named Planta Baja"})
    thin_walls = [row for row in walls if row["thickness"] <= 0.15]
    thick_walls = [row for row in walls if row["thickness"] > 0.15]
    area_brick = _sum(thin_walls, "net_area")
    area_block = _sum(thick_walls, "net_area")
    area_exterior = _sum([row for row in walls if row["position"] == "exterior"], "net_area")
    area_interior = _sum([row for row in walls if row["position"] == "interior"], "net_area")
    area_parapet = _sum([row for row in walls if row["position"] == "pretil"], "net_area")

    for slab in all_slabs:
        footprint_area = slab.get("footprint_area")
        slab["area"] = (
            _decimal(footprint_area)
            if footprint_area is not None
            else slab["volume"] / slab["height"] if slab["height"] > 0 else Decimal("0")
        )
    for space in spaces:
        footprint_area = space.get("footprint_area")
        space["area"] = (
            _decimal(footprint_area)
            if footprint_area is not None
            else space["volume"] / space["height"] if space["height"] > 0 else Decimal("0")
        )
    roof_slabs = [
        row for row in slabs
        if _contains(row["name"], "entrepiso")
        or _contains(row["name"], "losa azotea")
        or _contains(row["name"], "losa estructural entre")
    ]
    roof_area = _sum(roof_slabs, "area")
    ground_floor = [
        row for row in slabs
        if _contains(row["name"], "firme")
        and (_contains(row["storey"], "planta baja") or _contains(row["name"], "pb"))
    ]
    garage_floor = [
        row for row in slabs
        if _contains(row["name"], "cochera") and _contains(row["storey"], "planta baja")
    ]
    exterior_floor = [row for row in slabs if row["name"] == "Piso exterior"]
    roof = [row for row in slabs if row["name"] == "Losa azotea"]
    intermediate = [
        row for row in slabs
        if _contains(row["name"], "entrepiso")
        or _contains(row["name"], "losa estructural entre")
    ]
    inferred_slab_levels = False
    if slabs and not any((roof_slabs, ground_floor, garage_floor, exterior_floor, intermediate)):
        grouped_slabs: dict[str, list[dict[str, Any]]] = {}
        for slab in slabs:
            grouped_slabs.setdefault(str(slab.get("storey") or ""), []).append(slab)
        slab_levels = sorted(
            grouped_slabs.items(),
            key=lambda item: (
                min(
                    (
                        float(row["storey_elevation_m"])
                        for row in item[1]
                        if row.get("storey_elevation_m") is not None
                    ),
                    default=float("inf"),
                ),
                item[0],
            ),
        )
        if slab_levels:
            ground_floor = slab_levels[0][1]
            intermediate = [
                slab for _, rows in slab_levels[1:]
                for slab in rows
            ]
            roof_slabs = intermediate
            inferred_slab_levels = True
            builder.alerts.append({
                "code": "slab_levels_inferred_from_ifc_elevation",
                "detail": (
                    "El área construida se mide desde las huellas ARQ_PLACAS; las losas estructurales "
                    "coincidentes se agrupan por nivel para sus cantidades. Revisar la función y "
                    "clasificación de cada elemento estructural."
                    if architectural_slabs else
                    "Las losas no tienen nombres funcionales; el área se midió desde la huella geométrica "
                    "y se agrupó por nivel IFC. Confirmar si el nivel inferior corresponde a planta baja "
                    "y cuáles losas son entrepiso o cubierta."
                ),
            })
    bathrooms = [row for row in spaces if _contains(row["name"], "baño")]
    dry_spaces = [row for row in spaces if row not in bathrooms]
    ground_floor_area = _sum(ground_floor, "area")
    garage_floor_area = _sum(garage_floor, "area")
    intermediate_floor_area = _sum(intermediate, "area")
    measured_ground_slabs = ground_floor
    measured_intermediate_slabs = intermediate
    if architectural_slabs:
        architectural_levels: dict[str, list[dict[str, Any]]] = {}
        for slab in architectural_slabs:
            architectural_levels.setdefault(str(slab.get("storey") or ""), []).append(slab)
        ordered_architectural_levels = sorted(
            architectural_levels.items(),
            key=lambda item: (
                min(
                    (
                        float(row["storey_elevation_m"])
                        for row in item[1]
                        if row.get("storey_elevation_m") is not None
                    ),
                    default=float("inf"),
                ),
                item[0],
            ),
        )
        measured_ground_slabs = ordered_architectural_levels[0][1]
        measured_intermediate_slabs = [
            slab for _, rows in ordered_architectural_levels[1:]
            for slab in rows
        ]
        ground_floor_area = _sum(measured_ground_slabs, "area")
        intermediate_floor_area = _sum(measured_intermediate_slabs, "area")
    slab_area_breakdown = {
        "planta_baja": ground_floor_area,
        "entrepiso_y_niveles_superiores": intermediate_floor_area,
        "cochera_separada": garage_floor_area,
    }
    slab_footprint_area = sum(slab_area_breakdown.values(), Decimal("0"))
    built_area = None
    built_area_method = "MASTER_AREA_SCHEDULE_REQUIRED"
    builder.alerts.append({
        "code": "built_area_requires_master_schedule",
        "detail": (
            "Las huellas de losas miden estructura y pueden cubrir patios o vacíos; "
            "no se usan como área construida. Falta el cuadro de áreas validado del maestro."
        ),
    })
    slab_storeys = sorted({
        str(slab.get("storey") or "")
        for slab in (architectural_slabs or slabs)
        if slab.get("storey")
    })
    model_storeys = sorted({str(row.get("storey") or "") for row in features if row.get("storey")})
    missing_slab_storeys = (
        [] if architectural_slabs else sorted(set(model_storeys) - set(slab_storeys))
    )
    lot_area = (
        declared_site_lot[0] if declared_site_lot else _sum(exterior_floor, "area")
    )
    wall_length_ground = sum(
        (_decimal(row["gross_volume"]) / (_decimal(row["thickness"]) * _decimal(row["height"]))
         for row in ground_walls if row["thickness"] > 0 and row["height"] > 0),
        Decimal("0"),
    )
    column_count = len(columns)
    wc = [row for row in sanitary if _contains(row["name"], "inodoro")]
    stair_count = math.ceil(stairs[0]["height"] / config["stairs"]["riser_height_m"]) if stairs else 0

    def add(
        chapter: str,
        item: str,
        code: str,
        amount: Any,
        rule: str,
        waste_key: str | None = None,
        source_rows: list[dict[str, Any]] | None = None,
        quantity_status: str = "DERIVED_WITH_ASSUMPTIONS",
        missing_product_name: str | None = None,
        missing_unit: str = "",
    ) -> None:
        builder.add(
            chapter, item, code, amount, rule, waste_key, _ids(source_rows or []),
            quantity_status, missing_product_name, missing_unit,
        )

    chapter = "01 Preliminares"
    lot_area_rule = (
        f"Dimensiones declaradas en IfcSite.Name ({declared_site_lot[1]})"
        if declared_site_lot else
        f"Área geométrica IfcSlab Piso exterior = {lot_area:.2f} m²"
        if exterior_floor else
        "Área del lote no declarada en IfcSite ni medida como piso exterior"
    )
    add(
        chapter,
        "Localización y replanteo",
        "REF-REPLANTEO",
        lot_area,
        lot_area_rule,
        source_rows=exterior_floor,
        quantity_status="DECLARED_METADATA" if declared_site_lot else "DERIVED_WITH_ASSUMPTIONS",
    )

    chapter = "02 Cimentación (no modelada en IFC)"
    footing = config["foundation"]["footing_dimensions_m"]
    footing_volume = _decimal(footing[0]) * _decimal(footing[1]) * _decimal(footing[2])
    excavation_depth = _decimal(config["foundation"]["excavation_depth_m"])
    beam_width = _decimal(config["foundation"]["beam_width_m"])
    beam_height = _decimal(config["foundation"]["beam_height_m"])
    excavation = wall_length_ground * (beam_width + Decimal("0.20")) * excavation_depth + column_count * excavation_depth
    concrete_foundation = wall_length_ground * beam_width * beam_height + column_count * footing_volume
    add(chapter, "Excavación manual", "REF-EXCAVACION", excavation, "Muros PB × (ancho viga + 0,20) × profundidad + zapatas por columna", source_rows=ground_walls + columns, quantity_status="PARAMETRIC")
    add(chapter, "Concreto 3000 psi vigas y zapatas", config["concrete_codes"]["slabs"], concrete_foundation, "Muros PB × viga 0,30×0,40 + zapatas 0,80×0,80×0,40 por columna", "concrete", ground_walls + columns, "PARAMETRIC")
    add(chapter, "Acero de refuerzo cimentación", config["reinforcement_code"], concrete_foundation * _decimal(config["reinforcement_kg_per_m3"]["foundations"]), "Cuantía paramétrica de acero × volumen estimado de cimentación", "reinforcement", ground_walls + columns, "PARAMETRIC")
    add(chapter, "M.O. fundida concreto cimentación", "REF-MO-CONCRETO", concrete_foundation, "Volumen paramétrico de cimentación", source_rows=ground_walls + columns, quantity_status="PARAMETRIC")
    add(chapter, "Relleno y compactación", "REF-RELLENO", max(excavation - concrete_foundation, Decimal("0")), "Excavación − concreto", source_rows=ground_walls + columns, quantity_status="PARAMETRIC")

    chapter = "03 Estructura (IFC)"
    roof_volume = _sum(roof_slabs, "volume")
    column_volume = _sum(columns, "volume")
    lintel_volume = sum(
        ((_decimal(row["length"]) + Decimal("0.40")) * Decimal("0.12") * Decimal("0.15") for row in doors + windows),
        Decimal("0"),
    )
    stair_volume = _sum(stairs, "volume")
    concrete_floor = _sum(ground_floor, "volume")
    concrete_garage = _sum(garage_floor, "volume")
    concrete_exterior = _sum(exterior_floor, "volume")
    concrete_total = roof_volume + column_volume + concrete_floor + concrete_garage + concrete_exterior + lintel_volume + stair_volume
    reinforcement = (
        roof_volume * _decimal(config["reinforcement_kg_per_m3"]["slabs"])
        + column_volume * _decimal(config["reinforcement_kg_per_m3"]["columns"])
        + lintel_volume * _decimal(config["reinforcement_kg_per_m3"]["lintels"])
        + stair_volume * _decimal(config["reinforcement_kg_per_m3"]["stairs"])
    )
    slab_upper_item = (
        "Concreto 3000 psi losas de niveles superiores IFC"
        if inferred_slab_levels else
        "Concreto 3000 psi entrepisos y losa azotea"
    )
    slab_upper_rule = (
        "Volumen geométrico de losas IFC por encima del nivel inferior; función por confirmar"
        if inferred_slab_levels else
        "Σ volumen geométrico IfcSlab Entrepiso + Losa azotea"
    )
    ground_slab_item = (
        "Concreto 3000 psi losa del nivel inferior IFC"
        if inferred_slab_levels else
        "Concreto 3000 psi firme planta baja"
    )
    ground_slab_rule = (
        "Volumen geométrico de IfcSlab del nivel inferior; función por confirmar"
        if inferred_slab_levels else
        "Σ volumen geométrico IfcSlab Firme PB"
    )
    add(chapter, slab_upper_item, config["concrete_codes"]["slabs"], roof_volume, slab_upper_rule, "concrete", roof_slabs)
    add(chapter, "Concreto 4000 psi columnas", config["concrete_codes"]["columns"], column_volume, "Σ volumen geométrico de IfcColumn", "concrete", columns, missing_product_name="Concreto premezclado f'c=4000 psi (sin precio en catálogo)", missing_unit="m³")
    add(chapter, ground_slab_item, config["concrete_codes"]["slabs"], concrete_floor, ground_slab_rule, "concrete", ground_floor)
    add(chapter, "Concreto 3000 psi piso de cochera", config["concrete_codes"]["slabs"], concrete_garage, "Σ volumen geométrico IfcSlab Piso cochera", "concrete", garage_floor)
    add(chapter, "Concreto 3000 psi piso exterior", config["concrete_codes"]["slabs"], concrete_exterior, "Σ volumen geométrico IfcSlab Piso exterior", "concrete", exterior_floor)
    add(chapter, "Concreto 3000 psi dinteles", config["concrete_codes"]["slabs"], lintel_volume, "Σ (ancho de vano + 0,40) × 0,12 × 0,15 por puerta/ventana", source_rows=doors + windows)
    add(chapter, "Concreto 3000 psi escalera", config["concrete_codes"]["slabs"], stair_volume, "Σ volumen geométrico IfcStair", "concrete", stairs)
    add(chapter, "Acero de refuerzo G60", config["reinforcement_code"], reinforcement, "Cuantías paramétricas kg/m³ aplicadas al volumen IFC/derivado", "reinforcement", roof_slabs + columns + doors + windows + stairs)
    add(chapter, "Alambre de amarre", config["tie_wire_code"], reinforcement * _decimal(config["tie_wire_fraction_of_reinforcement"]), "Porcentaje paramétrico del peso de acero", source_rows=columns + roof_slabs + stairs)
    mesh_area = _decimal(config["mesh_panel_area_m2"]) * (Decimal("1") - _decimal(config["mesh_overlap_fraction"]))
    for name, rows in (
        (
            "losa nivel inferior IFC" if inferred_slab_levels else "firme planta baja",
            measured_ground_slabs,
        ),
        ("piso cochera", garage_floor),
        ("piso exterior", exterior_floor),
        ("entrepiso IFC", measured_intermediate_slabs) if inferred_slab_levels else ("entrepiso", []),
    ):
        area = _sum(rows, "area")
        add(chapter, f"Malla electrosoldada 6x6-10/10 {name}", config["mesh_code"], area / mesh_area, "Área de losa / área útil de panel con traslape", "mesh", rows)
    formwork_area = roof_area + sum((_decimal(row["footprint_perimeter"]) * _decimal(row["height"]) for row in columns), Decimal("0")) + sum((_decimal(row["dx"]) * _decimal(row["dy"]) * Decimal("1.4") for row in stairs), Decimal("0"))
    add(chapter, "Formaleta losas, columnas y escalera", "REF-FORMALETA", formwork_area, "Área inferior de losas + perímetro×altura de columnas + área supuesta de escalera", source_rows=roof_slabs + columns + stairs)
    add(chapter, "M.O. fundida y vibrada de concreto", "REF-MO-CONCRETO", concrete_total, "Σ m³ de concreto estructural estimado", source_rows=roof_slabs + columns + ground_floor + garage_floor + exterior_floor + doors + windows + stairs)
    add(chapter, "M.O. figurado y armado de acero", "REF-MO-ACERO", reinforcement, "Σ kg de acero estimado", source_rows=columns + roof_slabs + doors + windows + stairs)

    chapter = "04 Mampostería"
    masonry = config["masonry"]
    brick = masonry["brick_dimensions_m"]
    block = masonry["block_dimensions_m"]
    joint = _decimal(masonry["joint_width_m"])
    brick_units_m2 = Decimal("1") / ((_decimal(brick[0]) + joint) * (_decimal(brick[2]) + joint))
    brick_mortar = _decimal(brick[1]) - brick_units_m2 * _decimal(brick[0]) * _decimal(brick[1]) * _decimal(brick[2])
    block_units_m2 = Decimal("1") / ((_decimal(block[0]) + joint) * (_decimal(block[2]) + joint))
    block_mortar = _decimal(block[1]) - block_units_m2 * _decimal(block[0]) * _decimal(block[1]) * _decimal(block[2])
    mortar_volume = area_brick * brick_mortar + area_block * block_mortar
    add(chapter, "Ladrillo prensado en soga (muros e ≤ 15 cm)", masonry["brick_code"], area_brick * brick_units_m2, "Área neta de muros delgados × unidades/m² por dimensiones y junta", "brick", thin_walls)
    add(chapter, "Bloque de concreto 19×19×39 (muros e > 15 cm)", masonry["block_code"], area_block * block_units_m2, "Área neta de muros gruesos × unidades/m² por dimensiones y junta", "block", thick_walls)
    add(chapter, "Cemento para mortero de pega 1:4", "CO-001", mortar_volume * _decimal(masonry["mortar_cement_bags_per_m3"]), "Volumen de juntas × bultos de cemento/m³", "mortar", walls)
    add(chapter, "Arena para mortero de pega", "CO-002", mortar_volume * _decimal(masonry["mortar_sand_m3_per_m3"]), "Volumen de juntas × m³ de arena/m³", "mortar", walls)
    add(chapter, "M.O. mampostería", "REF-MO-MURO", area_brick + area_block, "Área neta de muros del IFC", source_rows=walls)

    chapter = "05 Pañetes"
    plaster_area = Decimal("2") * (area_brick + area_block)
    plaster_volume = plaster_area * _decimal(masonry["plaster_thickness_m"])
    add(chapter, "Cemento para pañete 1:4", "CO-001", plaster_volume * _decimal(masonry["mortar_cement_bags_per_m3"]), "Dos caras × área neta × espesor de pañete × bultos/m³", "mortar", walls)
    add(chapter, "Arena para pañete", "CO-002", plaster_volume * _decimal(masonry["mortar_sand_m3_per_m3"]), "Volumen de pañete × m³ de arena/m³", "mortar", walls)
    add(chapter, "M.O. pañete", "REF-MO-PANETE", plaster_area, "Dos caras sobre área neta de muros", source_rows=walls)

    chapter = "06 Pisos y enchapes"
    finishes = config["finishes"]
    porcelain_area = _sum(dry_spaces, "area") * (Decimal("1") + _decimal(finishes["circulation_factor"]))
    bathroom_floor_area = _sum(bathrooms, "area")
    stair_area = _decimal(stair_count) * (_decimal(config["stairs"]["tread_depth_m"]) + _decimal(config["stairs"]["riser_height_m"])) * _decimal(config["stairs"]["width_m"])
    bathroom_wall_area = sum((max(_decimal(row["footprint_perimeter"]) - Decimal("0.8"), Decimal("0")) * _decimal(finishes["bathroom_wall_tile_height_m"]) for row in bathrooms), Decimal("0"))
    adhesive_coverage = _decimal(finishes["coverage_m2_per_bag"]["tile_adhesive"])
    grout_coverage = _decimal(finishes["coverage_m2_per_bag"]["grout"])
    spacer_coverage = _decimal(finishes["coverage_m2_per_bag"]["spacers"])
    tile_total = porcelain_area + stair_area + bathroom_floor_area + bathroom_wall_area
    add(chapter, "Porcelanato 60×60 pisos (espacios + circulación)", "CO-010", porcelain_area, "Área de espacios no baño × (1 + circulación supuesta)", "tile", dry_spaces)
    add(chapter, "Porcelanato 60×60 escalera", "CO-010", stair_area, "Peldaños supuestos × (huella + contrahuella) × ancho", "tile", stairs)
    add(chapter, "Baldosa cerámica 60×60 pisos de baños", "CO-009", bathroom_floor_area, "Σ área geométrica de IfcSpace identificado como baño", "tile", bathrooms)
    add(chapter, "Cerámica de pared 30×60 baños", "CO-206", bathroom_wall_area, "(perímetro − puerta) × altura supuesta por baño", "tile", bathrooms)
    add(chapter, "Pegante para porcelanato 25 kg", "CO-012", (porcelain_area + stair_area) / adhesive_coverage, "Área de porcelanato / rendimiento de bulto", "adhesive", dry_spaces + stairs)
    add(chapter, "Pegante cerámico estándar 25 kg", "CO-011", (bathroom_floor_area + bathroom_wall_area) / adhesive_coverage, "Área de cerámica / rendimiento de bulto", "adhesive", bathrooms)
    add(chapter, "Boquilla 5 kg", "CO-215", tile_total / grout_coverage, "Área total de enchape / rendimiento de saco", "adhesive", dry_spaces + bathrooms + stairs)
    add(chapter, "Separadores 2 mm", "CO-228", tile_total / spacer_coverage, "Área total de enchape / rendimiento de bolsa", source_rows=dry_spaces + bathrooms + stairs)
    screed_volume = (porcelain_area + bathroom_floor_area) * _decimal(finishes["floor_screed_thickness_m"])
    add(chapter, "Cemento afinado de pisos 1:4", "CO-001", screed_volume * _decimal(masonry["mortar_cement_bags_per_m3"]), "Área de pisos × espesor de afinado × bultos/m³", "mortar", dry_spaces + bathrooms)
    add(chapter, "Arena afinado de pisos", "CO-002", screed_volume * _decimal(masonry["mortar_sand_m3_per_m3"]), "Volumen de afinado × arena/m³", "mortar", dry_spaces + bathrooms)
    add(chapter, "M.O. instalación enchapes y pisos", "REF-MO-ENCHAPE", tile_total, "Σ m² de pisos y cerámica de pared", source_rows=dry_spaces + bathrooms + stairs)
    if not spaces and slab_footprint_area > 0:
        # Sin recintos no hay receta de acabados: la partida queda visible y sin
        # precio en lugar de desaparecer del presupuesto.
        add(
            chapter,
            "Acabado de pisos (ambientes no identificados en el plano)",
            "UNSPECIFIED_FLOOR_FINISH",
            slab_footprint_area,
            "Huella de las losas IFC; incluye posibles muros, vacíos y exteriores",
            source_rows=measured_ground_slabs + measured_intermediate_slabs + garage_floor,
            quantity_status="SPECIFICATION_REQUIRED",
            missing_product_name="Acabado de piso pendiente de definir por ambiente",
            missing_unit="m²",
        )
        builder.alerts.append({
            "code": "spaces_not_modelled",
            "detail": (
                "El plano no identifica ambientes (IfcSpace): no se calcularon enchapes, pisos de baño "
                "ni aparatos por recinto, y las salidas eléctricas son solo la dotación mínima. "
                "Agregue los ambientes en el DXF (capa ESPACIO) y vuelva a convertir."
            ),
        })

    chapter = "07 Impermeabilización"
    roof_area = _sum(roof, "area")
    bathroom_waterproof_area = bathroom_floor_area + sum((_decimal(row["footprint_perimeter"]) * Decimal("0.30") for row in bathrooms), Decimal("0"))
    roof_slope_volume = roof_area * _decimal(finishes["roof_slope_mortar_m3_per_m2"])
    coverage = finishes["coverage_m2_per_bag"]
    add(chapter, "Impermeabilizante acrílico azotea", "CO-201", roof_area / _decimal(coverage["acrylic_waterproofing"]), "Área de azotea / rendimiento por cuñete", "paint", roof)
    add(chapter, "Impermeabilizante cementoso baños", "CO-020", bathroom_waterproof_area / _decimal(coverage["cementitious_waterproofing"]), "Piso de baño + 0,30 m de muro / rendimiento por bulto", "paint", bathrooms)
    add(chapter, "Cemento mortero de pendiente azotea", "CO-001", roof_slope_volume * _decimal(masonry["mortar_cement_bags_per_m3"]), "Área azotea × espesor paramétrico × bultos/m³", "mortar", roof)
    add(chapter, "Arena mortero de pendiente azotea", "CO-002", roof_slope_volume * _decimal(masonry["mortar_sand_m3_per_m3"]), "Volumen de pendiente × arena/m³", "mortar", roof)
    add(chapter, "M.O. impermeabilización", "REF-MO-IMPER", roof_area + bathroom_waterproof_area, "Áreas de azotea y baños impermeabilizadas", source_rows=roof + bathrooms)
    if roofs:
        add(
            chapter,
            "Sistema de cubierta a dos aguas (material y fijaciones por especificar)",
            "UNSPECIFIED_ROOF_SYSTEM",
            sum((_decimal(row.get("top_area") or row.get("surface_area") or 0) for row in roofs), Decimal("0")),
            "Área de la cara superior de IfcRoof; no se asigna un producto sin especificación",
            source_rows=roofs,
            quantity_status="SPECIFICATION_REQUIRED",
            missing_product_name="Producto de cubierta pendiente de especificación",
            missing_unit="m²",
        )

    chapter = "08 Estuco y pintura"
    interior_paint_area = area_exterior + Decimal("2") * area_interior - bathroom_wall_area + roof_area
    exterior_paint_area = area_exterior + Decimal("2") * area_parapet
    add(chapter, "Estuco interior 25 kg", "CO-018", interior_paint_area / _decimal(coverage["stucco"]), "Muros interiores + cielos − enchapes / rendimiento", "paint", walls + roof_slabs)
    add(chapter, "Pintura interior tipo 1 (cuñete 5 gal, 2 manos)", "CO-019", interior_paint_area / _decimal(coverage["interior_paint"]), "Área interior / rendimiento por cuñete", "paint", walls + roof_slabs)
    add(chapter, "Pintura texturizada exterior (cuñete 5 gal, 2 manos)", "CO-188", exterior_paint_area / _decimal(coverage["exterior_paint"]), "Fachada y pretiles / rendimiento por cuñete", "paint", walls)
    for code, count, label in (("CO-194", 4, "rodillos"), ("CO-195", 4, "brochas"), ("CO-196", 3, "bandejas")):
        add(chapter, f"Consumible pintura: {label}", code, count, "Dotación estimada para dos oficiales")
    add(chapter, "Cinta de enmascarar", "CO-197", (interior_paint_area + exterior_paint_area) / Decimal("120"), "Un rollo por 120 m² pintados")
    add(chapter, "M.O. estuco y pintura", "REF-MO-PINTURA", interior_paint_area + exterior_paint_area, "Área interior y exterior terminada", source_rows=walls + roof_slabs)

    chapter = "09 Carpintería y cocina"
    wooden_doors = [row for row in doors if not _contains(row["material"], "vidrio")]
    glass_doors = [row for row in doors if _contains(row["material"], "vidrio")]
    add(chapter, "Puertas de madera con marco y cerradura", "REF-PUERTA", len(wooden_doors), "Conteo de IfcDoor no clasificado como vidrio", source_rows=wooden_doors)
    add(chapter, "Cancel corredizo vidrio/aluminio", "REF-CANCEL", sum((_decimal(row["length"]) * _decimal(row["height"]) for row in glass_doors), Decimal("0")), "Ancho × alto de puertas clasificadas como vidrio", source_rows=glass_doors)
    add(chapter, "Ventanas de aluminio y vidrio", "REF-VENTANA", sum((_decimal(row["length"]) * _decimal(row["height"]) for row in windows), Decimal("0")), "Ancho × alto de IfcWindow", source_rows=windows)
    kitchens = [row for row in furniture if row["name"] == "Cocina integral"]
    add(chapter, "Cocina integral", "REF-COCINA", _sum(kitchens, "length"), "Longitud geométrica de módulos Cocina integral", source_rows=kitchens)
    add(chapter, "Barandal escalera y terraza", "REF-BARANDAL", _decimal(config["stairs"]["guardrail_length_m"]), "Supuesto fijo no modelado", source_rows=stairs, quantity_status="PARAMETRIC")

    chapter = "10 Aparatos sanitarios"
    lavatories = [row for row in sanitary if _contains(row["name"], "lavabo")]
    laundry_sinks = [row for row in sanitary if _contains(row["name"], "lavadero")]
    add(chapter, "Inodoros", "REF-INODORO", len(wc), "Conteo de IfcSanitaryTerminal Inodoro", source_rows=wc)
    add(chapter, "Lavamanos con grifería", "REF-LAVAMANOS", len(lavatories), "Conteo de IfcSanitaryTerminal Lavabo", source_rows=lavatories)
    add(chapter, "Lavadero", "REF-LAVADERO", len(laundry_sinks), "Conteo de IfcSanitaryTerminal Lavadero", source_rows=laundry_sinks)
    add(chapter, "Grifería de ducha", "REF-DUCHA", len(bathrooms), "Una ducha supuesta por cada espacio baño", source_rows=bathrooms)

    chapter = "11 Hidrosanitarias (paramétricas)"
    plumbing = config["plumbing"]
    water_points = len(wc) + len(lavatories) + len(bathrooms) + len(laundry_sinks) + int(plumbing["extra_water_points"])
    sanitary_points = len(lavatories) + len(bathrooms) + len(laundry_sinks) + int(plumbing["extra_water_points"])
    pipe_4 = len(wc) * _decimal(plumbing["m_4_inch_per_wc"]) + _decimal(plumbing["extra_m_4_inch"])
    pipe_2 = sanitary_points * _decimal(plumbing["m_2_inch_per_point"])
    add(chapter, 'Tubo PVC sanitario 4"', "CO-014", pipe_4 / Decimal("6"), "Metros por WC + bajante / barra de 6 m", "pipe", sanitary + bathrooms, "PARAMETRIC")
    add(chapter, 'Tubo PVC sanitario 2"', "CO-015", pipe_2 / Decimal("6"), "Metros por punto / barra de 6 m", "pipe", sanitary + bathrooms, "PARAMETRIC")
    add(chapter, 'Codo PVC 90° 4"', "CO-148", len(wc) * 2 + 4, "Dos por WC + cuatro accesorios", source_rows=wc, quantity_status="PARAMETRIC")
    add(chapter, 'Yee PVC 4"', "CO-149", len(wc) + 2, "Una por WC + dos accesorios", source_rows=wc, quantity_status="PARAMETRIC")
    add(chapter, 'Adaptador macho PVC 2"', "CO-150", sanitary_points, "Uno por punto sanitario 2 pulgadas", source_rows=sanitary + bathrooms, quantity_status="PARAMETRIC")
    add(chapter, "Cemento solvente PVC", "CO-152", (pipe_4 + pipe_2) / Decimal("30"), "Un envase por 30 m de tubería", "pipe", sanitary + bathrooms, "PARAMETRIC")
    add(chapter, 'Tubo PVC presión 1" (acometida)', "CO-134", _decimal(plumbing["m_1_inch_supply"]) / Decimal("6"), "Longitud supuesta / barra de 6 m", "pipe", quantity_status="PARAMETRIC")
    add(chapter, 'Tubo PEX 1/2" agua potable', "CO-140", water_points * _decimal(plumbing["m_pex_per_water_point"]), "Puntos de agua × metros supuestos por punto", "pipe", sanitary + bathrooms, "PARAMETRIC")
    add(chapter, 'Válvula de bola 1/2"', "CO-144", water_points, "Una por punto de agua", source_rows=sanitary + bathrooms, quantity_status="PARAMETRIC")
    add(chapter, 'Válvula de compuerta 1" (registro general)', "CO-143", 1, "Una válvula general supuesta", quantity_status="PARAMETRIC")
    add(chapter, "Cinta teflón", "CO-153", water_points, "Un rollo por punto de agua", source_rows=sanitary + bathrooms, quantity_status="PARAMETRIC")
    add(chapter, "M.O. instalación hidrosanitaria", "REF-MO-HS", water_points + sanitary_points, "Puntos de agua + puntos sanitarios", source_rows=sanitary + bathrooms, quantity_status="PARAMETRIC")

    chapter = "12 Eléctricas (paramétricas)"
    electrical = config["electrical"]
    luminaires = sum(max(1, math.ceil(_decimal(row["volume"]) / _decimal(row["height"]) / _decimal(electrical["m2_per_luminaire"]))) for row in spaces) + int(electrical["extra_luminaires"])
    outlets = sum(max(2, math.ceil(_decimal(row["footprint_perimeter"]) / _decimal(electrical["perimeter_m_per_outlet"]))) for row in spaces) + int(electrical["extra_outlets"])
    gfci = min(int(electrical["gfci_outlets"]), outlets)
    normal_outlets = outlets - gfci
    switches = math.ceil(luminaires * 0.7)
    circuits = math.ceil(luminaires / 10) + math.ceil(outlets / 6) + int(electrical["dedicated_circuits"])
    panel_code = "CO-173" if circuits + int(electrical["30a_breakers"]) <= 12 else "CO-174"
    electrical_outlets = luminaires + outlets
    add(chapter, "Cable THHN 14 AWG (iluminación)", "CO-156", luminaires * int(electrical["cable_m_per_light"]), "Salidas de iluminación × metros de cable supuestos", "cable", spaces, "PARAMETRIC")
    add(chapter, "Cable THHN 12 AWG (tomas)", "CO-017", outlets * int(electrical["cable_m_per_outlet"]), "Tomas × metros de cable supuestos", "cable", spaces, "PARAMETRIC")
    add(chapter, "Cable THHN 10 AWG (acometida y dedicados)", "CO-155", int(electrical["service_cable_m"]), "Longitud de acometida supuesta", "cable", quantity_status="PARAMETRIC")
    add(chapter, 'Tubo conduit PVC 1/2"', "CO-161", electrical_outlets * _decimal(electrical["conduit_m_per_outlet"]) / Decimal("3"), "Salidas × metros por salida / tubo de 3 m", "pipe", spaces, "PARAMETRIC")
    add(chapter, 'Caja octagonal 4"', "CO-164", luminaires, "Una por luminaria", source_rows=spaces, quantity_status="PARAMETRIC")
    add(chapter, "Caja rectangular 2 gang", "CO-165", outlets + switches, "Tomas + interruptores", source_rows=spaces, quantity_status="PARAMETRIC")
    add(chapter, "Lámpara LED 18W", "CO-176", luminaires, "Una por salida de iluminación", source_rows=spaces, quantity_status="PARAMETRIC")
    add(chapter, "Interruptor sencillo 15A", "CO-167", switches, "70 % de luminarias", source_rows=spaces, quantity_status="PARAMETRIC")
    add(chapter, "Tomacorriente dúplex 15A", "CO-169", normal_outlets, "Tomas totales − GFCI", source_rows=spaces, quantity_status="PARAMETRIC")
    add(chapter, "Tomacorriente GFCI 20A", "CO-170", gfci, "Zonas húmedas, según supuesto paramétrico", source_rows=bathrooms, quantity_status="PARAMETRIC")
    add(chapter, "Breaker 20A", "CO-171", circuits, "Circuitos estimados", source_rows=spaces, quantity_status="PARAMETRIC")
    add(chapter, "Breaker 30A", "CO-172", int(electrical["30a_breakers"]), "Cargas dedicadas supuestas", quantity_status="PARAMETRIC")
    add(chapter, "Panel de distribución", panel_code, 1, f"Dimensionamiento paramétrico a {circuits + int(electrical['30a_breakers'])} polos", quantity_status="PARAMETRIC")
    add(chapter, "M.O. instalación eléctrica", "REF-MO-ELEC", electrical_outlets, "Luminarias + tomas estimadas", source_rows=spaces, quantity_status="PARAMETRIC")

    if built_area is not None:
        add(
            "13 Remate", "Aseo y limpieza final", "REF-LIMPIEZA",
            built_area, "Área construida declarada y validada en el maestro",
            source_rows=ground_floor + intermediate, quantity_status="MASTER_DECLARED",
        )

    scope_model = None
    if Path(ifc_path).is_file():
        import ifcopenshell

        scope_model = ifcopenshell.open(str(ifc_path))
    scope_coverage = build_ifc_scope_coverage(scope_model, features)
    scope_gaps = []
    if not spaces:
        scope_gaps.append("SPACES_NOT_MODELLED")
    if not columns:
        scope_gaps.append("STRUCTURAL_COLUMNS_NOT_MODELLED")
        builder.alerts.append({
            "code": "structural_columns_not_modelled",
            "detail": "El IFC no contiene IfcColumn; el presupuesto no incluye concreto ni acero de columnas.",
        })
    if not beams:
        scope_gaps.append("STRUCTURAL_BEAMS_NOT_MODELLED")
        builder.alerts.append({
            "code": "structural_beams_not_modelled",
            "detail": "El IFC no contiene IfcBeam; el presupuesto no incluye vigas ni su acero de refuerzo.",
        })
    if not slabs:
        scope_gaps.append("STRUCTURAL_SLABS_NOT_MODELLED")
        builder.alerts.append({
            "code": "structural_slabs_not_modelled",
            "detail": "El IFC no contiene IfcSlab; no se cuantifican losas de entrepiso ni firme desde el modelo.",
        })
    elif not ground_floor:
        scope_gaps.append("GROUND_FLOOR_SLAB_NOT_MODELLED")
        builder.alerts.append({
            "code": "ground_floor_slab_not_modelled",
            "detail": "El IFC no contiene Firme PB; el área construida y las partidas de piso no incluyen planta baja.",
        })
    if missing_slab_storeys:
        scope_gaps.append("SLABS_MISSING_FROM_IFC_LEVELS")
        builder.alerts.append({
            "code": "slabs_missing_from_ifc_levels",
            "detail": (
                "No se encontró IfcSlab en estos niveles con elementos IFC: "
                + ", ".join(missing_slab_storeys)
                + ". El área de losas medida no representa necesariamente toda el área construida."
            ),
        })
    if roofs:
        scope_gaps.append("ROOF_SYSTEM_UNSPECIFIED")
        builder.alerts.append({
            "code": "roof_system_unspecified",
            "detail": "La geometría de cubierta no contiene material, fijaciones, soporte ni drenaje; la partida queda sin precio.",
        })
    for gap in scope_coverage["gaps"]:
        scope_gaps.append(gap)
        builder.alerts.append({
            "code": f"ifc_scope_{gap.lower()}",
            "detail": f"Brecha de alcance IFC: {gap}.",
        })
    scope_gaps = list(dict.fromkeys(scope_gaps))
    summary = _budget_summary(builder.lines, builder.alerts, ruleset, built_area)
    summary["lot_area_m2"] = lot_area if declared_site_lot or exterior_floor else None
    summary["lot_area_source"] = (
        f"IfcSite.Name: {declared_site_lot[1]}" if declared_site_lot else
        "Geometría de IfcSlab Piso exterior" if exterior_floor else None
    )
    summary["built_area_breakdown_m2"] = None
    summary["built_area_method"] = built_area_method
    summary["slab_footprint_area_m2"] = slab_footprint_area
    summary["slab_area_breakdown_m2"] = slab_area_breakdown
    summary["area_cost_per_m2_available"] = (
        built_area is not None and built_area > 0
        and not missing_slab_storeys
    )
    if not summary["area_cost_per_m2_available"]:
        for scenario in summary["scenarios"].values():
            scenario["total_per_m2"] = None
    summary["slab_storey_coverage"] = {
        "represented_storeys": slab_storeys,
        "model_storeys": slab_storeys if architectural_slabs else model_storeys,
        "missing_storeys": missing_slab_storeys,
        "represented_count": len(slab_storeys),
        "model_count": len(slab_storeys) if architectural_slabs else len(model_storeys),
        "coverage_basis": "ARQ_PLACAS" if architectural_slabs else "IFC_SLABS",
    }
    summary["scope_complete"] = not scope_gaps
    summary["scope_gaps"] = scope_gaps
    summary["scope_coverage"] = scope_coverage
    if summary["estimated_share_percent"] > Decimal("50"):
        builder.alerts.append({
            "code": "estimated_cost_share_over_50_percent",
            "detail": (
                f"{summary['estimated_share_percent']:.2f}% del subtotal tasado es estimado; "
                "requiere cotizaciones y revisión antes de cualquier uso contractual."
            ),
        })
    canonical = {
        "ruleset_version": ruleset["version"],
        "ruleset_sha256": ruleset_sha256,
        "ruleset_status": ruleset["status"],
        "features": features,
        "lines": builder.lines,
        "summary": summary,
        "alerts": builder.alerts,
    }
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return {
        "ruleset_version": ruleset["version"],
        "ruleset_sha256": ruleset_sha256,
        "ruleset_status": ruleset["status"],
        "lines": builder.lines,
        "summary": summary,
        "alerts": builder.alerts,
        "features": features,
        "output_sha256": hashlib.sha256(encoded).hexdigest(),
    }


def _budget_summary(
    lines: list[dict[str, Any]],
    alerts: list[dict[str, str]],
    ruleset: dict[str, Any],
    built_area: Decimal | None,
) -> dict[str, Any]:
    priced = [line for line in lines if line["price_source"] in {"CATALOG", "ESTIMATED"}]
    missing = [line for line in lines if line["price_source"] == "NO_PRICE"]
    totals: dict[str, Decimal] = {}
    for key in ("min", "average", "max"):
        totals[key] = sum((_decimal(line[f"subtotal_{key}"] or 0) for line in priced), Decimal("0"))
    catalog_average = sum((_decimal(line["subtotal_average"] or 0) for line in priced if line["price_source"] == "CATALOG"), Decimal("0"))
    estimated_average = sum((_decimal(line["subtotal_average"] or 0) for line in priced if line["price_source"] == "ESTIMATED"), Decimal("0"))
    direct_average = totals["average"]
    aiu = ruleset["aiu"]
    rates = {
        "administration": _decimal(aiu["administration_rate"]),
        "contingency": _decimal(aiu["contingency_rate"]),
        "profit": _decimal(aiu["profit_rate"]),
        "iva": _decimal(ruleset["tax"]["iva_rate"]),
    }
    complete = not missing
    scenarios: dict[str, dict[str, Decimal]] = {}
    for key, direct in totals.items():
        admin = direct * rates["administration"]
        contingency = direct * rates["contingency"]
        profit = direct * rates["profit"]
        iva = profit * rates["iva"] if aiu["iva_on_profit_only"] else Decimal("0")
        scenarios[key] = {
            "direct": direct,
            "administration": admin,
            "contingency": contingency,
            "profit": profit,
            "iva_on_profit": iva,
            "total": direct + admin + contingency + profit + iva,
            "total_per_m2": (
                (direct + admin + contingency + profit + iva) / built_area
                if built_area is not None and built_area > 0 else None
            ),
        }
    return {
        "country_code": ruleset["jurisdiction"],
        "currency": ruleset["currency"],
        "cost_summary_label": (
            "Costo directo (sin indirectos ni impuesto)"
            if ruleset["jurisdiction"] == "PE"
            else "Costo preliminar con AIU"
        ),
        "tax_label": ruleset["tax"].get("tax_label", "IVA sobre utilidad"),
        "ruleset_status": ruleset["status"],
        "priced_lines": len(priced),
        "unpriced_lines": len(missing),
        "estimated_share_percent": (
            estimated_average / direct_average * Decimal("100") if direct_average else Decimal("0")
        ),
        "catalog_share_percent": (
            catalog_average / direct_average * Decimal("100") if direct_average else Decimal("0")
        ),
        "catalog_average": catalog_average,
        "estimated_average": estimated_average,
        "direct_average": direct_average,
        "built_area_m2": built_area,
        "aiu_rates": {
            "administration": rates["administration"],
            "contingency": rates["contingency"],
            "profit": rates["profit"],
            "iva": rates["iva"],
        },
        "scenarios": scenarios,
        "complete": complete,
        "alerts": alerts,
    }
