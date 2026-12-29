export const SERVICE_WORKFLOW = {
  "draft-zero": {
    classification: "DRAFT_SERVICE",
    description: "Crear propuesta desde cero con DXF e IFC borrador, presupuesto estimado y gemelo demostrativo. Los hallazgos quedan visibles para corregir.",
    importTitle: "Construye una propuesta desde cero",
  },
  "draft-dxf": {
    classification: "DRAFT_SERVICE",
    description: "Subir DXF existente para generar un IFC borrador y un preanálisis; revisa unidades, datos faltantes y omisiones.",
    importTitle: "Convierte un DXF existente a IFC borrador",
  },
  "professional-dxf": {
    classification: "PROFESSIONAL_REVIEW_SERVICE",
    description: "Preparar DXF para el expediente profesional después de aceptar la propuesta. Requiere revisión y evidencias del responsable; el servicio no concede autorización de obra.",
    importTitle: "Prepara el DXF para revisión profesional",
  },
  "professional-ifc": {
    classification: "PROFESSIONAL_REVIEW_SERVICE",
    description: "Cargar IFC y vincular planos, memorias, responsable, firma y TSA para revisión del expediente. La carga no equivale a autorización de construcción.",
    importTitle: "Carga el IFC y su expediente profesional",
  },
  "digital-twin": {
    classification: "DIGITAL_TWIN_SERVICE",
    description: "Abrir una demo comercial. Los activos reales requieren revisar y registrar previamente sus evidencias de autorización; esta pantalla no las verifica.",
    importTitle: "Elige demo o prepara activos para revisión",
  },
} as const;

export type BimService = keyof typeof SERVICE_WORKFLOW;

export const PROFESSIONAL_REVIEW_REQUIREMENTS = [
  {
    id: "professional",
    label: "Profesional responsable",
    detail: "Nombre e identificación, matrícula o licencia aplicable y vigencia.",
  },
  {
    id: "discipline",
    label: "Disciplina y jurisdicción",
    detail: "Disciplina revisada, municipio/departamento y alcance de competencia.",
  },
  {
    id: "deliverable",
    label: "Versión, alcance y normativa",
    detail: "Archivo exacto, versión/hash, alcance revisado y normas/criterios utilizados.",
  },
  {
    id: "review",
    label: "Revisión, condiciones y firma",
    detail: "Fecha, resultado, observaciones/condiciones y firma o autorización verificable.",
  },
] as const;

export interface ProfessionalSubmissionData {
  name?: string;
  credential?: string;
  expiry?: string;
  discipline?: string;
  jurisdiction?: string;
  acknowledged?: boolean;
}

export function validateProfessionalSubmission(
  service: BimService,
  data: ProfessionalSubmissionData,
  missingDocuments: string[],
): string[] {
  if (SERVICE_WORKFLOW[service].classification !== "PROFESSIONAL_REVIEW_SERVICE") return [];

  const errors: string[] = [];
  if (
    !data.name?.trim()
    || !data.credential?.trim()
    || !data.expiry
    || !data.discipline?.trim()
    || !data.jurisdiction?.trim()
    || !data.acknowledged
  ) {
    errors.push("Completa profesional responsable, matrícula/identificación, disciplina, jurisdicción, vigencia y confirmación definitiva.");
  }
  if (missingDocuments.length) errors.push("Faltan documentos obligatorios para la entrega definitiva.");
  return errors;
}
