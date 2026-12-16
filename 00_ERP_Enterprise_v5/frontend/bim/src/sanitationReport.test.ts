// @vitest-environment node
import { describe, expect, it } from "vitest";
import { DxfSanitationAssessment } from "./api";
import { renderSanitationReportHtml } from "./sanitationReport";

describe("informe HTML de saneamiento BIM", () => {
  it("incluye brechas accionables y escapa texto procedente del DXF", () => {
    const assessment: DxfSanitationAssessment = {
      schema_version: "dxf-ifc-sanitation-v1",
      generated_at_utc: "2026-12-12T00:00:00Z",
      overall_status: "INCOMPLETE_REVIEW_REQUIRED",
      contract_budget_eligibility: "NOT_READY",
      preliminary_takeoff_eligibility: "AVAILABLE_FOR_REVIEW",
      source: { filename: "<plan>.dxf", sha256: "a".repeat(64) },
      generated: {
        element_count: 1,
        category_counts: { Muros: 1 },
        ifc_sha256: "b".repeat(64),
        unit_decision: {
          status: "AUTO_SELECTED_FROM_DIMENSION_EVIDENCE",
          selected_interpretation: "m",
          factor_to_meters: 1,
          selection_mode: "automatic",
          automatic_selection_applied: true,
        },
        roof_configuration: "none",
        completed_or_proposed_items: [{
          item: "Geometría BIM",
          status: "GENERATED_AS_PROPOSAL",
          details: "Extrusión preliminar",
        }],
      },
      unresolved: {
        gap_count: 1,
        gaps: [{
          id: "MEP_DISCIPLINE_NOT_EVIDENCED",
          severity: "BLOCKING",
          status: "NOT_DETECTED_IN_LAYER_NAMES",
          finding: "No se detectó MEP",
          required_action: "Adjuntar planos coordinados",
          responsible: "Especialista MEP",
        }],
        excluded_entity_count: 1,
        excluded_entity_reason_counts: { NO_SEMANTIC_CLASSIFICATION: 1 },
        ambiguous_entity_count: 0,
        structural_evidence_status: "NOT_DETECTED",
        mep_evidence_status: "NOT_DETECTED",
      },
      decision: "No apto para construcción ni presupuesto contractual.",
    };

    const html = renderSanitationReportHtml(assessment, [{
      handle: "A1",
      entity_type: "INSERT",
      layer: "<script>",
      block_name: null,
      reason: "NO_SEMANTIC_CLASSIFICATION",
      classification_status: "UNCLASSIFIED",
      classification_candidates: [],
    }]);

    expect(html).toContain("&lt;plan&gt;.dxf");
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
    expect(html).toContain("MEP_DISCIPLINE_NOT_EVIDENCED");
    expect(html).toContain("Adjuntar planos coordinados");
    expect(html).toContain("NOT_READY");
    expect(html).toContain(`IFC preliminar generado · SHA-256:</strong> <span class="meta">${"b".repeat(64)}`);
  });
});
