import { describe, expect, it } from "vitest";
import { cadConversionAvailability } from "./conversionAvailability";
import type { ConversionCapabilities } from "./api";

const available: ConversionCapabilities = {
  converter_available: true,
  dxf_to_ifc_enabled: true,
  dwg_to_dxf_enabled: true,
  cad_agent_configured: true,
  reason: null,
};

describe("disponibilidad de conversión CAD", () => {
  it("no permite enviar archivos antes de verificar la sesión y el servicio", () => {
    const result = cadConversionAvailability("plano.dxf", false, null, null);
    expect(result.enabled).toBe(false);
    expect(result.message).toContain("Inicia sesión");
  });

  it("explica fallos de verificación sin habilitar el envío", () => {
    const result = cadConversionAvailability("plano.dxf", true, null, "503 /conversion/capabilities");
    expect(result.enabled).toBe(false);
    expect(result.message).toContain("503 /conversion/capabilities");
    expect(result.message).toContain("No se enviará");
  });

  it("bloquea DXF cuando el conversor no está configurado o no responde", () => {
    const result = cadConversionAvailability("plano.dxf", true, {
      ...available,
      converter_available: false,
      dxf_to_ifc_enabled: false,
      dwg_to_dxf_enabled: false,
      reason: "unavailable",
    }, null);
    expect(result.enabled).toBe(false);
    expect(result.message).toContain("no responde");
  });

  it("bloquea la carga si el agente CAD no está configurado", () => {
    const result = cadConversionAvailability(
      "plano.dxf",
      true,
      { ...available, cad_agent_configured: false },
      null,
    );
    expect(result.enabled).toBe(false);
    expect(result.message).toContain("CAD_AGENT_URL");
    expect(result.message).toContain("no se envió");
  });

  it("permite DXF, pero no DWG, cuando el worker está disponible y DWG sigue apagado", () => {
    const capabilities = { ...available, dwg_to_dxf_enabled: false, reason: "dwg_disabled" as const };
    expect(cadConversionAvailability("plano.dxf", true, capabilities, null).enabled).toBe(true);

    const dwg = cadConversionAvailability("plano.dwg", true, capabilities, null);
    expect(dwg.enabled).toBe(false);
    expect(dwg.message).toContain("Exporta el archivo como DXF");
  });

  it("habilita ambos formatos solo cuando sus capacidades están activas", () => {
    expect(cadConversionAvailability("plano.dxf", true, available, null).enabled).toBe(true);
    expect(cadConversionAvailability("plano.dwg", true, available, null).enabled).toBe(true);
  });
});
