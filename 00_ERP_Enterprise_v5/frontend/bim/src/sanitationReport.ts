import { DxfSanitationAssessment } from "./api";

const escapeHtml = (value: unknown) => String(value ?? "").replace(/[&<>"']/g, (character) => ({
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
}[character] ?? character));

export function renderSanitationReportHtml(
  assessment: DxfSanitationAssessment,
  excludedEntities: Array<{
    handle: string;
    entity_type: string | null;
    layer: string | null;
    block_name: string | null;
    reason: string;
    classification_status: string | null;
    classification_candidates: string[];
  }> = [],
  excludedEntitiesTruncated = false,
): string {
  const categories = Object.entries(assessment.generated.category_counts)
    .map(([category, count]) => `<tr><td>${escapeHtml(category)}</td><td>${count}</td></tr>`)
    .join("");
  const proposed = assessment.generated.completed_or_proposed_items
    .map((item) => `<li><strong>${escapeHtml(item.item)}</strong> — ${escapeHtml(item.status)}<br>${escapeHtml(item.details)}</li>`)
    .join("");
  const gaps = assessment.unresolved.gaps
    .map((gap) => `<article class="gap"><h3>${escapeHtml(gap.id)} · ${escapeHtml(gap.severity)}</h3><p>${escapeHtml(gap.finding)}</p><p><strong>Acción:</strong> ${escapeHtml(gap.required_action)}</p><p><strong>Responsable:</strong> ${escapeHtml(gap.responsible)} · ${escapeHtml(gap.status)}</p></article>`)
    .join("");
  const exclusions = Object.entries(assessment.unresolved.excluded_entity_reason_counts)
    .map(([reason, count]) => `<li>${escapeHtml(reason)}: ${count}</li>`)
    .join("");
  const excludedRows = excludedEntities
    .map((entity) => `<tr><td>${escapeHtml(entity.handle)}</td><td>${escapeHtml(entity.entity_type)}</td><td>${escapeHtml(entity.layer)}</td><td>${escapeHtml(entity.block_name)}</td><td>${escapeHtml(entity.reason)}</td><td>${escapeHtml(entity.classification_status)}</td><td>${escapeHtml(entity.classification_candidates.join(", "))}</td></tr>`)
    .join("");
  const unit = assessment.generated.unit_decision;
  const unitLabel = unit.selected_interpretation === "m"
    ? "metros"
    : unit.selected_interpretation === "mm" ? "milímetros" : "unidad declarada por el DXF";

  return `<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Informe de saneamiento BIM · ${escapeHtml(assessment.source.filename)}</title>
<style>
body{font:16px/1.55 system-ui,Segoe UI,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#17212b;background:#f4f7fa}
h1,h2{color:#143b5a}header,.panel,.gap{background:#fff;border:1px solid #d5e0e8;border-radius:10px;padding:1rem 1.25rem;margin:1rem 0}
.status{font-size:1.2rem;font-weight:700;color:#9a4c00}.warning{background:#fff4d8;border-left:5px solid #d89714;padding:1rem}
table{border-collapse:collapse;width:100%;background:#fff}th,td{text-align:left;padding:.6rem;border-bottom:1px solid #d5e0e8}
.meta{color:#51616e;overflow-wrap:anywhere}.gap h3{margin:.1rem 0 .5rem;color:#8a2f27}
@media print{body{background:#fff;margin:0}.panel,.gap,header{break-inside:avoid;box-shadow:none}}
</style></head><body>
<header><h1>Informe de saneamiento y completitud DXF → IFC</h1>
<p class="status">${escapeHtml(assessment.overall_status)} · Elegibilidad de presupuesto contractual: ${escapeHtml(assessment.contract_budget_eligibility)}</p>
<p><strong>Fuente:</strong> ${escapeHtml(assessment.source.filename)}<br><strong>SHA-256:</strong> <span class="meta">${escapeHtml(assessment.source.sha256)}</span></p>
${assessment.generated.ifc_sha256 ? `<p><strong>IFC preliminar generado · SHA-256:</strong> <span class="meta">${escapeHtml(assessment.generated.ifc_sha256)}</span></p>` : ""}
<p class="meta">Generado UTC: ${escapeHtml(assessment.generated_at_utc)} · Esquema ${escapeHtml(assessment.schema_version)}</p></header>
<section class="warning"><strong>Conclusión:</strong> ${escapeHtml(assessment.decision)}</section>
<section class="panel"><h2>Unidad y alcance generado</h2>
<p>Unidad aplicada: <strong>${unitLabel}</strong> · ${escapeHtml(unit.factor_to_meters)} m/unidad · modo ${escapeHtml(unit.selection_mode)} · ${escapeHtml(unit.status)}.</p>
<p>Tratamiento de cubierta/losas: ${escapeHtml(assessment.generated.roof_configuration)}.</p>
<p>${assessment.generated.element_count} elementos IFC preliminares. La geometría derivada de un plano 2D no confirma alturas, espesores, materiales ni diseño.</p>
<table><thead><tr><th>Categoría</th><th>Elementos</th></tr></thead><tbody>${categories}</tbody></table>
<h3>Datos generados o propuestas</h3><ul>${proposed}</ul></section>
<section class="panel"><h2>Brechas pendientes (${assessment.unresolved.gap_count})</h2>
<p>Ambigüedades: ${assessment.unresolved.ambiguous_entity_count} · Exclusiones registradas: ${assessment.unresolved.excluded_entity_count}.</p>
<p>Estado evidencia estructural: ${escapeHtml(assessment.unresolved.structural_evidence_status)} · MEP: ${escapeHtml(assessment.unresolved.mep_evidence_status)}.</p>
${gaps}</section>
<section class="panel"><h2>Desglose de exclusiones</h2>
<p>Los motivos pueden corresponder a etapas/filtros y no deben sumarse como entidades únicas. Registros detallados: ${excludedEntities.length}${excludedEntitiesTruncated ? " (listado truncado por límite del conversor)" : ""}.</p><ul>${exclusions}</ul>
<div style="overflow:auto"><table><thead><tr><th>Handle</th><th>Tipo</th><th>Capa</th><th>Bloque</th><th>Motivo</th><th>Estado</th><th>Candidatos</th></tr></thead><tbody>${excludedRows}</tbody></table></div></section>
<footer class="meta"><p>Este documento es una evaluación automática de datos y trazabilidad. No es certificación, diseño firmado, presupuesto aprobado ni autorización para construir.</p></footer>
</body></html>`;
}
