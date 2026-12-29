export type BudgetCountry = "CO" | "PE";

export type TakeoffSelection = {
  countryCode: BudgetCountry;
  rulesetVersion: string;
};

export function selectTakeoffRuleset(
  _filename: string,
  profile: string,
  country: string,
): TakeoffSelection {
  if (country !== "CO" && country !== "PE") {
    throw new Error("Selecciona un país compatible para generar el presupuesto.");
  }
  if (profile !== "auto") {
    throw new Error("El perfil de cantidades seleccionado no es compatible.");
  }

  return {
    countryCode: country,
    rulesetVersion: country === "PE" ? "ifc-budget-proposal-v1-pe" : "ifc-budget-proposal-v1-co",
  };
}
