from decimal import Decimal

from backend.app.modules.digital_twin.domain.cs05_budget import (
    _BudgetBuilder,
    _budget_summary,
    _load_complements,
    calculate_cs05_budget,
    load_cs05_ruleset,
)


def test_cs05_ruleset_is_explicitly_proposed_for_colombia():
    ruleset = load_cs05_ruleset()

    assert ruleset["version"] == "cs05-diagnostic-v1"
    assert ruleset["status"] == "proposed"
    assert ruleset["jurisdiction"] == "CO"
    assert {"CO-001", "CO-295", "CO-298"}.issubset(ruleset["catalog_codes"])


def test_peru_budget_uses_pen_catalog_and_does_not_apply_cop_complements_or_taxes():
    ruleset = load_cs05_ruleset("PE")
    complements = _load_complements("PE")
    builder = _BudgetBuilder(
        catalog={
            "PE-001": {
                "name": "Cemento",
                "unit": "Bolsa 42.5 kg",
                "minimum": "30.00",
                "average": "31.00",
                "maximum": "33.00",
                "currency": "PEN",
            }
        },
        complements=complements,
        waste={},
        country_code="PE",
    )

    builder.add("04 Mampostería", "Cemento", "CO-001", 2, "cantidad × precio")
    priced_summary = _budget_summary(builder.lines, [], ruleset, Decimal("10"))
    budget = calculate_cs05_budget(
        "unused.ifc",
        {},
        features=[{
            "global_id": "roof-guid",
            "express_id": 1,
            "entity_class": "IfcRoof",
            "name": "Cubierta propuesta",
            "storey": "Planta Baja",
            "surface_area": 12.5,
            "volume": 0,
        }],
        country_code="PE",
    )

    assert ruleset["version"] == "cs05-diagnostic-v1-pe"
    assert ruleset["catalog_codes"][0] == "PE-001"
    assert ruleset["currency"] == "PEN"
    assert ruleset["aiu"]["administration_rate"] == 0
    assert complements["REF-PUERTA"]["minimum"] is None
    assert complements["REF-PUERTA"]["currency"] == "PEN"
    assert builder.lines[0]["code"] == "PE-001"
    assert builder.lines[0]["subtotal_average"] == Decimal("62.00")
    assert priced_summary["scenarios"]["average"]["total"] == Decimal("62.00")
    assert budget["summary"]["country_code"] == "PE"
    assert budget["summary"]["currency"] == "PEN"
    assert "peru_tax_and_indirect_costs_not_applied" in {
        alert["code"] for alert in budget["alerts"]
    }


def test_builder_preserves_purchase_rounding_and_observed_price_range():
    builder = _BudgetBuilder(
        catalog={
            "CO-001": {
                "name": "Cemento",
                "unit": "kg",
                "category": "Materiales",
                "minimum": Decimal("90"),
                "average": Decimal("100"),
                "maximum": Decimal("120"),
                "price_observation_id": "observation-1",
                "source_name": "Ref. Mercado CO",
                "observed_on": "2026-12-01",
                "tax_treatment": "INCLUDED",
            }
        },
        complements=_load_complements(),
        waste={"mortar": 0.10},
    )

    builder.add("04 Mampostería", "Cemento", "CO-001", "1.234", "cantidad × 10% desperdicio", "mortar", ["guid-b", "guid-a"])

    line = builder.lines[0]
    assert line["purchase_quantity"] == Decimal("1.36")
    assert line["subtotal_average"] == Decimal("136.00")
    assert line["price_source"] == "CATALOG"
    assert line["price_observation_id"] == "observation-1"
    assert line["source_global_ids"] == ["guid-a", "guid-b"]


def test_builder_normalizes_catalog_price_strings_before_subtotal_calculation():
    builder = _BudgetBuilder(
        catalog={
            "CO-001": {
                "name": "Cemento",
                "unit": "Un",
                "minimum": "90.00",
                "average": "100.00",
                "maximum": "120.00",
            }
        },
        complements=_load_complements(),
        waste={},
    )

    builder.add("04 Mampostería", "Cemento", "CO-001", 2, "cantidad × precio")

    line = builder.lines[0]
    assert line["unit_price_average"] == Decimal("100.00")
    assert line["subtotal_average"] == Decimal("200.00")


def test_builder_labels_missing_catalog_price_instead_of_zero_cost():
    builder = _BudgetBuilder(catalog={}, complements=_load_complements(), waste={})

    builder.add("03 Estructura", "Acero", "CO-297", 2, "cantidad derivada", source_ids=["guid-1"])

    line = builder.lines[0]
    assert line["price_source"] == "NO_PRICE"
    assert line["subtotal_average"] is None
    assert builder.alerts == [{"code": "catalog_price_missing", "detail": "CO-297"}]


def test_builder_preserves_unit_and_description_for_an_unresolved_product():
    builder = _BudgetBuilder(catalog={}, complements=_load_complements(), waste={})

    builder.add(
        "07 Impermeabilización",
        "Sistema de cubierta a dos aguas",
        "UNSPECIFIED_ROOF_SYSTEM",
        85.6,
        "Área geométrica; producto por especificar",
        quantity_status="SPECIFICATION_REQUIRED",
        missing_product_name="Producto de cubierta pendiente de especificación",
        missing_unit="m²",
    )

    line = builder.lines[0]
    assert line["price_source"] == "NO_PRICE"
    assert line["product"] == "Producto de cubierta pendiente de especificación"
    assert line["unit"] == "m²"
    assert line["quantity_status"] == "SPECIFICATION_REQUIRED"
    assert line["subtotal_average"] is None


def test_budget_calculation_keeps_unspecified_roof_unpriced():
    budget = calculate_cs05_budget(
        "unused.ifc",
        {},
        features=[{
            "global_id": "roof-guid",
            "express_id": 1,
            "entity_class": "IfcRoof",
            "name": "Cubierta propuesta",
            "storey": "Planta Baja",
            "surface_area": 12.5,
            "volume": 0,
        }],
    )

    roof_line = next(line for line in budget["lines"] if line["code"] == "UNSPECIFIED_ROOF_SYSTEM")
    assert roof_line["work_quantity"] == Decimal("12.5")
    assert roof_line["unit"] == "m²"
    assert roof_line["price_source"] == "NO_PRICE"
    assert "STRUCTURAL_BEAMS_NOT_MODELLED" in budget["summary"]["scope_gaps"]
    assert budget["summary"]["scope_coverage"]["openings"]["doors"]["status"] == "NOT_MODELED"
    assert budget["summary"]["scope_coverage"]["systems"]["water"]["status"] == "NOT_MODELED"
    assert budget["summary"]["scope_coverage"]["control_ready"] is False


def test_cs05_scope_coverage_counts_doors_and_windows_from_extracted_features():
    budget = calculate_cs05_budget(
        "unused.ifc",
        {},
        features=[
            {
                "global_id": "door-guid",
                "express_id": 1,
                "entity_class": "IfcDoor",
                "name": "Puerta principal",
                "storey": "Planta Baja",
                "material": "Madera",
                "length": 0.9,
                "height": 2.1,
            },
            {
                "global_id": "window-guid",
                "express_id": 2,
                "entity_class": "IfcWindow",
                "name": "Ventana sala",
                "storey": "Planta Baja",
                "length": 1.2,
                "height": 1.0,
            },
        ],
    )

    coverage = budget["summary"]["scope_coverage"]
    assert coverage["openings"]["doors"]["element_count"] == 1
    assert coverage["openings"]["windows"]["element_count"] == 1
    assert "WATER_SYSTEM_NOT_MODELED" in budget["summary"]["scope_gaps"]


def test_budget_classifies_named_intermediate_slab_and_excludes_garage_from_residential_area():
    slabs = [
        ("Firme / losa PB", "Planta Baja", "47.061", "7.059", "0.15"),
        ("Piso cochera", "Planta Baja", "21.034", "2.103", "0.10"),
        ("Losa entrepiso 20 cm", "Planta Alta", "68.749", "13.750", "0.20"),
        ("Losa azotea 20 cm", "Azotea", "64.650", "12.930", "0.20"),
    ]
    features = [{
        "global_id": f"slab-{index}",
        "express_id": index,
        "entity_class": "IfcSlab",
        "name": name,
        "storey": storey,
        "footprint_area": Decimal(area),
        "volume": Decimal(volume),
        "height": Decimal(height),
    } for index, (name, storey, area, volume, height) in enumerate(slabs, start=1)]

    budget = calculate_cs05_budget("unused.ifc", {}, features=features)
    summary = budget["summary"]
    slab_concrete = next(
        line for line in budget["lines"]
        if line["item"] == "Concreto 3000 psi entrepisos y losa azotea"
    )

    assert summary["built_area_m2"] == Decimal("115.810")
    assert summary["built_area_breakdown_m2"] == {
        "planta_baja_firme": Decimal("47.061"),
        "entrepiso": Decimal("68.749"),
        "cochera_separada": Decimal("21.034"),
    }
    assert slab_concrete["work_quantity"] == Decimal("26.680")


def test_estimated_and_catalog_cost_shares_remain_separate():
    builder = _BudgetBuilder(
        catalog={
            "CO-001": {
                "name": "Cemento",
                "unit": "Un",
                "category": "Materiales",
                "minimum": Decimal("80"),
                "average": Decimal("100"),
                "maximum": Decimal("120"),
                "price_observation_id": "observation-1",
                "source_name": "Ref. Mercado CO",
                "observed_on": "2026-12-01",
                "tax_treatment": "INCLUDED",
            }
        },
        complements=_load_complements(),
        waste={},
    )
    builder.add("01", "Cemento", "CO-001", 1, "catálogo")
    builder.add("01", "Replanteo", "REF-REPLANTEO", 1, "estimado")

    summary = _budget_summary(builder.lines, builder.alerts, load_cs05_ruleset(), Decimal("10"))

    assert summary["catalog_average"] == Decimal("100")
    assert summary["estimated_average"] == Decimal("5000")
    assert summary["estimated_share_percent"] == Decimal("98.03921568627450980392156863")
    assert summary["scenarios"]["average"]["total"] == Decimal("5964.45")
    assert summary["scenarios"]["average"]["total_per_m2"] == Decimal("596.445")
    assert summary["complete"] is True
