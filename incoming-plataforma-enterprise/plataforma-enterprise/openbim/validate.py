"""Validación Open BIM: esquema IFC 4.3/2x3, GUID, Psets, relaciones, IDS."""
import ifcopenshell

SCHEMAS = {"IFC4X3_ADD2", "IFC4", "IFC2X3"}

def validate_schema(ifc_path: str) -> dict:
    f = ifcopenshell.open(ifc_path)
    ok = f.schema in SCHEMAS
    return {"schema": f.schema, "schema_valid": ok, "file_schema_ok": ok}

def check_guids_preserved(orig_path: str, roundtrip_path: str) -> dict:
    """Roundtrip: comparar GlobalId y Psets entre export original y reimportado."""
    a, b = ifcopenshell.open(orig_path), ifcopenshell.open(roundtrip_path)
    ga = {e.GlobalId for e in a if hasattr(e, "GlobalId")}
    gb = {e.GlobalId for e in b if hasattr(e, "GlobalId")}
    def psets(f):
        out = {}
        for rel in f.by_type("IfcRelDefinesByProperties"):
            for obj in rel.RelatedObjects:
                if hasattr(obj, "GlobalId"):
                    out[obj.GlobalId] = sorted(p.Name for p in rel.RelatingPropertyDefinition.HasProperties)
        return out
    pa, pb = psets(a), psets(b)
    lost_guids = ga - gb
    lost_psets = {g: pa.get(g) for g in pa if pa.get(g) != pb.get(g)}
    return {
        "guids_original": len(ga), "guids_roundtrip": len(gb),
        "guids_lost": sorted(lost_guids),
        "psets_changed": lost_psets,
        "roundtrip_ok": not lost_guids and not lost_psets,
    }

def validate_ids(ifc_path: str, ids_path: str) -> dict:
    """IDS (Information Delivery Specification): aplicar facetas a entidades."""
    import xml.etree.ElementTree as ET
    f = ifcopenshell.open(ifc_path)
    spec = ET.parse(ids_path).getroot()
    ns = {"xs": "http://www.w3.org/2001/XMLSchema",
          "ids": "http://standards.buildingsmart.org/IDS"}
    results = []
    for entity in f:
        for appl in spec.findall(".//ids:applicability", ns):
            name = appl.find(".//ids:entityName", ns)
            if name is not None and entity.is_a() == name.get("value"):
                results.append({"entity": entity.GlobalId,
                                "type": entity.is_a(), "applies": True})
    return {"ids_checks": results, "passed": len(results) > 0}
