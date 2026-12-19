import type { ConversionCapabilities } from "./api";

export interface CadConversionAvailability {
  enabled: boolean;
  message: string;
}

export function cadConversionAvailability(
  filename: string,
  isConnected: boolean,
  capabilities: ConversionCapabilities | null,
  verificationError: string | null,
): CadConversionAvailability {
  if (!isConnected) {
    return { enabled: false, message: "Inicia sesión para verificar si la conversión está habilitada." };
  }
  if (verificationError) {
    return {
      enabled: false,
      message: `No se pudo verificar el conversor (${verificationError}). No se enviará el archivo.`,
    };
  }
  if (!capabilities) {
    return { enabled: false, message: "El estado del conversor aún no se ha verificado. No se enviará el archivo." };
  }
  if (!capabilities.cad_agent_configured) {
    return {
      enabled: false,
      message: "El agente CAD no está configurado en este entorno. Configure CAD_AGENT_URL y CAD_AGENT_TOKEN; no se envió el archivo.",
    };
  }

  const isDwg = /\.dwg$/i.test(filename);
  const dxfReady = capabilities.converter_available && capabilities.dxf_to_ifc_enabled;
  if (!dxfReady) {
    const message = capabilities.reason === "unavailable"
      ? "El conversor no responde. No se envió el archivo."
      : "El conversor no está configurado en este entorno. No se envió el archivo.";
    return { enabled: false, message };
  }

  if (isDwg && !capabilities.dwg_to_dxf_enabled) {
    if (capabilities.reason === "gpl_review_required") {
      return {
        enabled: false,
        message: "DWG→DXF sigue desactivado porque falta la revisión GPL. Exporta a DXF para continuar.",
      };
    }
    return {
      enabled: false,
      message: "DWG→DXF está desactivado en este entorno. Exporta el archivo como DXF para continuar.",
    };
  }

  return { enabled: true, message: "" };
}
