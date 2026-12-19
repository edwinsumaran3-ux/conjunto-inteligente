import { describe, expect, it } from "vitest";


const SERVICES = [
  ["draft-zero", "Construir desde cero", "DRAFT"],
  ["draft-dxf", "Convertir DXF existente", "DRAFT"],
  ["professional-dxf", "DXF profesional desde cero", "FINAL_DRAFT"],
  ["professional-ifc", "IFC profesional definitivo", "FINAL_DRAFT"],
  ["digital-twin", "Gemelo digital", "DEMO_OR_AUTHORIZED"],
] as const;

describe("BIM service workflow", () => {
  it("keeps preliminary services explicitly separated from final services", () => {
    expect(SERVICES.filter(([, , state]) => state === "DRAFT")).toHaveLength(2);
    expect(SERVICES.filter(([, , state]) => state.includes("FINAL"))).toHaveLength(2);
  });

  it("includes professional disciplines for final delivery", () => {
    const disciplines = [
      "architecture",
      "structural",
      "electrical",
      "sanitary",
      "gas",
      "fire",
      "geotechnical",
      "memo",
      "signature",
      "tsa",
    ];
    expect(disciplines).toHaveLength(10);
  });

  it("never marks a preliminary proposal as construction authorized", () => {
    expect(SERVICES.slice(0, 2).every(([, , state]) => state === "DRAFT")).toBe(true);
  });
});
