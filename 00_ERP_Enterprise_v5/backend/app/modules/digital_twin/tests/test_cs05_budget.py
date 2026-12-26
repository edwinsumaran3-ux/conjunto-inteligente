from decimal import Decimal

from backend.app.modules.digital_twin.domain.cs05_budget import (
    _BudgetBuilder,
    _budget_summary,
    _load_complements,
    calculate_cs05_budget,
    load_cs05_master_catalog,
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


def test_master_price_book_is_colombian_fallback_and_keeps_source_uncertainty():
    catalog = load_cs05_master_catalog()
    complements = _load_complements()

    assert catalog["CO-295"]["minimum"] == Decimal("450000")
    assert catalog["CO-295"]["average"] == Decimal("490000")
    assert catalog["CO-295"]["maximum"] == Decimal("530000")
    assert catalog["CO-295"]["tax_treatment"] == "UNKNOWN"
    # 585.000–625.000 COP antes de IVA, más 19 %.
    assert catalog["CO-296"]["minimum"] == Decimal("696150")
    assert catalog["CO-296"]["average"] == Decimal("719950")
    assert catalog["CO-296"]["maximum"] == Decimal("743750")
    assert catalog["CO-296"]["tax_treatment"] == "INCLUDED"
    assert "Maestro-SAP-Obra-CS05.xlsx" in catalog["CO-295"]["source_name"]
    assert complements["REF-EXCAVACION"]["source_name"] == "Maestro-SAP-Obra-CS05.xlsx"
    assert complements["REF-EXCAVACION"]["average"] == Decimal("55000")
    assert load_cs05_master_catalog("PE") == {}


def test_tenant_catalog_observation_takes_precedence_over_master_estimate():
    builder = _BudgetBuilder(
        catalog={
            "CO-295": {
                "name": "Concreto contratado",
                "unit": "m³",
                "minimum": Decimal("800"),
                "average": Decimal("900"),
                "maximum": Decimal("1000"),
                "source_name": "Tenant verified catalog",
            },
        },
        complements={
            "CO-295": {
                "name": "Maestro estimate",
                "unit": "m³",
                "minimum": Decimal("400"),
                "average": Decimal("500"),
                "maximum": Decimal("600"),
                "source": "ESTIMATED",
                "source_name": "Maestro SAP",
                "line_type": "Material",
            },
        },
        waste={},
    )

    builder.add("03 Estructura", "Concreto", "CO-295", 1, "geometría IFC")

    assert builder.lines[0]["price_source"] == "CATALOG"
    assert builder.lines[0]["unit_price_average"] == Decimal("900")
    assert builder.lines[0]["price_source_name"] == "Tenant verified catalog"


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


def test_missing_spaces_and_column_concrete_price_stay_visible():
    budget = calculate_cs05_budget(
        "unused.ifc",
        {},
        features=[
            {
                "global_id": "slab", "express_id": 1, "entity_class": "IfcSlab",
                "name": "Losas 01", "storey": "Planta Baja", "footprint_area": 40,
                "height": 0.15, "volume": 6,
            },
            {
                "global_id": "column", "express_id": 2, "entity_class": "IfcColumn",
                "name": "Columna", "storey": "Planta Baja", "height": 2.65, "volume": 0.2385,
                "footprint_perimeter": 1.2,
            },
        ],
    )

    floor = next(line for line in budget["lines"] if line["code"] == "UNSPECIFIED_FLOOR_FINISH")
    assert floor["work_quantity"] == Decimal("40")
    assert floor["price_source"] == "NO_PRICE"
    column = next(line for line in budget["lines"] if line["code"] == "CO-296")
    assert column["unit"] == "m³"
    assert column["price_source"] == "NO_PRICE"
    assert "SPACES_NOT_MODELLED" in budget["summary"]["scope_gaps"]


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


def test_budget_classifies_named_slabs_without_inferring_built_area():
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

    assert summary["built_area_m2"] is None
    assert summary["built_area_breakdown_m2"] is None
    assert summary["slab_area_breakdown_m2"] == {
        "planta_baja": Decimal("47.061"),
        "entrepiso_y_niveles_superiores": Decimal("68.749"),
        "cochera_separada": Decimal("21.034"),
    }
    assert summary["slab_footprint_area_m2"] == Decimal("136.844")
    assert summary["built_area_method"] == "MASTER_AREA_SCHEDULE_REQUIRED"
    assert summary["area_cost_per_m2_available"] is False
    assert slab_concrete["work_quantity"] == Decimal("26.680")


def test_unlabeled_ifc_slabs_use_measured_footprints_and_report_missing_levels():
    features = []
    slab_specs = [
        ("Planta 3", "2.65", [("13.845", "0.692"), ("34.090", "1.705"), ("1.505", "0.075")]),
        ("Planta 4", "5.45", [("13.845", "0.692"), ("34.090", "1.704"), ("1.505", "0.075")]),
    ]
    express_id = 1
    for storey, elevation, slabs in slab_specs:
        for footprint, volume in slabs:
            features.append({
                "global_id": f"slab-{express_id}",
                "express_id": express_id,
                "entity_class": "IfcSlab",
                "name": f"Losas {express_id:02d}",
                "storey": storey,
                "storey_elevation_m": Decimal(elevation),
                "footprint_area": Decimal(footprint),
                "footprint_perimeter": Decimal("30"),
                "height": Decimal("0.05"),
                "volume": Decimal(volume),
            })
            express_id += 1
    for index, storey in enumerate(("Planta 1", "Planta Alta", "Planta 5", "Planta 6"), start=20):
        features.append({
            "global_id": f"beam-{index}",
            "express_id": index,
            "entity_class": "IfcBeam",
            "name": "Viga",
            "storey": storey,
            "volume": Decimal("0"),
        })

    budget = calculate_cs05_budget("unused.ifc", {}, features=features)
    summary = budget["summary"]

    assert summary["built_area_m2"] is None
    assert summary["slab_footprint_area_m2"] == Decimal("98.880")
    assert summary["built_area_method"] == "MASTER_AREA_SCHEDULE_REQUIRED"
    assert summary["area_cost_per_m2_available"] is False
    assert summary["slab_storey_coverage"]["represented_count"] == 2
    assert summary["slab_storey_coverage"]["model_count"] == 6
    assert summary["scope_complete"] is False
    assert "SLABS_MISSING_FROM_IFC_LEVELS" in summary["scope_gaps"]
    assert any(line["item"] == "Concreto 3000 psi losas de niveles superiores IFC" for line in budget["lines"])
    assert any(line["item"] == "Concreto 3000 psi losa del nivel inferior IFC" for line in budget["lines"])


def test_architectural_dxf_slab_footprints_are_not_treated_as_built_area():
    features = []
    floor_levels = [
        ("Planta Baja", "0", "83.930", "12.590", "ARQ_PLACAS"),
        ("Planta 3", "2.65", "49.621", "2.481", "ARQ_PLACAS"),
        ("Planta 3", "2.65", "49.440", "2.472", "EST_LOSA"),
        ("Planta 4", "5.45", "49.621", "2.481", "ARQ_PLACAS"),
        ("Planta 4", "5.45", "49.440", "2.472", "EST_LOSA"),
    ]
    for index, (storey, elevation, area, volume, layer) in enumerate(floor_levels, start=1):
        features.append({
            "global_id": f"slab-{index}",
            "express_id": index,
            "entity_class": "IfcSlab",
            "name": f"Placas {index}",
            "storey": storey,
            "storey_elevation_m": Decimal(elevation),
            "source_dxf_layer": layer,
            "footprint_area": Decimal(area),
            "footprint_perimeter": Decimal("30"),
            "height": Decimal("0.05"),
            "volume": Decimal(volume),
        })

    budget = calculate_cs05_budget("unused.ifc", {}, features=features)
    summary = budget["summary"]
    upper_mesh = next(
        line for line in budget["lines"]
        if line["item"] == "Malla electrosoldada 6x6-10/10 entrepiso IFC"
    )

    assert summary["built_area_m2"] is None
    assert summary["built_area_breakdown_m2"] is None
    assert summary["slab_footprint_area_m2"] == Decimal("183.172")
    assert summary["slab_area_breakdown_m2"] == {
        "planta_baja": Decimal("83.930"),
        "entrepiso_y_niveles_superiores": Decimal("99.242"),
        "cochera_separada": Decimal("0"),
    }
    assert summary["built_area_method"] == "MASTER_AREA_SCHEDULE_REQUIRED"
    assert summary["area_cost_per_m2_available"] is False
    assert summary["slab_storey_coverage"]["coverage_basis"] == "ARQ_PLACAS"
    assert summary["slab_storey_coverage"]["missing_storeys"] == []
    assert "SLABS_MISSING_FROM_IFC_LEVELS" not in summary["scope_gaps"]
    assert upper_mesh["source_global_ids"] == ["slab-2", "slab-4"]
    assert not any(line["code"] == "REF-LIMPIEZA" for line in budget["lines"])
    assert "built_area_requires_master_schedule" in {
        alert["code"] for alert in budget["alerts"]
    }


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
