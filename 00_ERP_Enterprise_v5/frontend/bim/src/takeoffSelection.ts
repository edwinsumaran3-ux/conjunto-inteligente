export type BudgetCountry = "CO" | "PE";

export type TakeoffSelection = {
  countryCode: BudgetCountry;
  rulesetVersion: string;
};

export function selectTakeoffRuleset(
  filename: string,
  profile: string,
  country: string,
): TakeoffSelection {
  if (country !== "CO" && country !== "PE") {
    throw new Error("Selecciona un país compatible para generar el presupuesto.");
  }
  if (profile !== "auto" && profile !== "cs05-diagnostic-v1") {
    throw new Error("El perfil de presupuesto seleccionado no es compatible.");
  }

  const useCs05Rules = profile === "cs05-diagnostic-v1" || (
    profile === "auto"
    && /(?:^|[^a-z0-9])(?:cs[\s_-]?0?5|casa[\s_-]?cs[\s_-]?0?5)(?=$|[^a-z0-9])/i.test(filename)
  );

  return {
    countryCode: country,
    rulesetVersion: useCs05Rules
      ? country === "PE" ? "cs05-diagnostic-v1-pe" : "cs05-diagnostic-v1"
      : country === "PE" ? "ifc-budget-proposal-v1-pe" : "ifc-budget-proposal-v1-co",
  };
}
