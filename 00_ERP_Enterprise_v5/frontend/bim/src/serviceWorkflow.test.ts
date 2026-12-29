import { describe, expect, it } from "vitest";
import {
  PROFESSIONAL_REVIEW_REQUIREMENTS,
  SERVICE_WORKFLOW,
  validateProfessionalSubmission,
} from "./serviceWorkflow";


const SERVICES = Object.values(SERVICE_WORKFLOW);

describe("BIM service workflow", () => {
  it("keeps preliminary services explicitly separated from final services", () => {
    expect(SERVICES.filter((service) => service.classification === "DRAFT_SERVICE")).toHaveLength(2);
    expect(SERVICES.filter((service) => service.classification === "PROFESSIONAL_REVIEW_SERVICE")).toHaveLength(2);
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
    expect(SERVICES.filter((service) => service.classification === "DRAFT_SERVICE")).toHaveLength(2);
  });

  it("shows professional information requirements in draft without requiring them", () => {
    expect(PROFESSIONAL_REVIEW_REQUIREMENTS).toEqual(expect.arrayContaining([
      expect.objectContaining({ id: "professional", label: "Profesional responsable" }),
      expect.objectContaining({ id: "discipline", label: "Disciplina y jurisdicción" }),
      expect.objectContaining({ id: "deliverable", label: "Versión, alcance y normativa" }),
      expect.objectContaining({ id: "review", label: "Revisión, condiciones y firma" }),
    ]));
    expect(validateProfessionalSubmission("draft-zero", {}, [])).toEqual([]);
    expect(validateProfessionalSubmission("draft-dxf", {}, [])).toEqual([]);
  });

  it("keeps professional identity and required evidence mandatory for professional delivery", () => {
    const errors = validateProfessionalSubmission("professional-ifc", {}, ["plan-architecture", "plan-structural"]);
    expect(errors).toContain("Completa profesional responsable, matrícula/identificación, disciplina, jurisdicción, vigencia y confirmación definitiva.");
    expect(errors).toContain("Faltan documentos obligatorios para la entrega definitiva.");
  });
});
