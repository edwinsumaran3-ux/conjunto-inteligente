import { describe, expect, it } from "vitest";
import { selectTakeoffRuleset } from "./takeoffSelection";

describe("selección automática del presupuesto de conversión", () => {
  it("usa el ruleset IFC general para proyectos que no son CS-05", () => {
    expect(selectTakeoffRuleset("edificio.dxf", "auto", "CO")).toEqual({
      countryCode: "CO",
      rulesetVersion: "ifc-budget-proposal-v1-co",
    });
  });

  it("usa el ruleset universal aunque el archivo tenga un nombre antiguo", () => {
    expect(selectTakeoffRuleset("Casa-CS05.dxf", "auto", "CO").rulesetVersion)
      .toBe("ifc-budget-proposal-v1-co");
  });

  it("mantiene el presupuesto general localizado para Perú", () => {
    expect(selectTakeoffRuleset("edificio.ifc", "auto", "PE").rulesetVersion)
      .toBe("ifc-budget-proposal-v1-pe");
  });

  it("rechaza una configuración que dejaría la conversión sin presupuesto", () => {
    expect(() => selectTakeoffRuleset("edificio.dxf", "auto", ""))
      .toThrow("Selecciona un país compatible");
    expect(() => selectTakeoffRuleset("edificio.dxf", "none", "CO"))
      .toThrow("perfil de cantidades");
  });
});
