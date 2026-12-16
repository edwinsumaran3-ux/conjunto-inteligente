"""Memoria de calculo - machine-readable JSON + human LaTeX report."""
from __future__ import annotations
import json
from app.schemas import EngineeringReport, DesignRequest


def memo_json(req: DesignRequest, rep: EngineeringReport) -> bytes:
    doc = {
        "document": "MEMORIA DE CALCULO ESTRUCTURAL",
        "project_id": str(req.project_id),
        "revision": req.revision,
        "codes": {"rc": req.code, "loads": "ASCE 7-22",
                  "seismic": "ASCE 7-22 Ch.11/12", "foundation": "ACI 318-19 Ch.13"},
        "materials": req.material.model_dump(),
        "load_combinations": rep.model_dump()["combos"],
        "beam_design": rep.model_dump()["beams"],
        "column_design": rep.model_dump()["columns"],
        "foundation_design": rep.model_dump()["footings"],
        "mep_conflicts": rep.model_dump()["mep_conflicts"],
        "verification": {
            "all_checks_pass": rep.all_checks_pass,
            "warnings": rep.warnings,
            "disclaimer": ("Documento generado asistido por IA. Requiere firma de "
                           "ingeniero estructural habilitado antes de construccion "
                           "o tramite de licencia. Estado: DRAFT."),
        },
    }
    return json.dumps(doc, indent=2, ensure_ascii=False).encode()


def memo_tex(req: DesignRequest, rep: EngineeringReport) -> bytes:
    beam_rows = "\n".join(
        f"{b.beam_id} & {b.span_m:.2f} & {b.mu_knm:.1f} & {b.phi_mn_knm:.1f} & "
        f"{b.utilization:.2f} & {b.as_prov_cm2:.1f} & {'OK' if b.ok else 'FALLA'} \\\\"
        for b in rep.beams)
    tex = rf"""\documentclass[11pt]{{article}}
\usepackage[utf8]{{inputenc}}\usepackage{{booktabs,geometry}}
\geometry{{margin=2.2cm}}\title{{Memoria de Calculo Estructural - {req.project_id}}}
\author{{Generacion asistida por IA - PENDIENTE FIRMA PROFESIONAL}}
\begin{{document}}\maketitle
\section*{{Advertencia}}
ESTADO: DRAFT. Este documento requiere revision y firma de un ingeniero
estructural habilitado (D.T.O./COPNIA segun jurisdiccion) antes de construir
o tramitar licencia. No constituye plano certificado.
\section{{Cargas y combinaciones (ASCE 7-22)}}
D={req.loads.dead_load_kpa} kPa,\quad L={req.loads.live_load_kpa} kPa,\quad
Lr={req.loads.roof_live_kpa} kPa
\section{{Diseno de vigas (ACI 318-19)}}
\begin{{tabular}}{{lrrrrrr}}\toprule
ID & L(m) & $M_u$ & $\phi M_n$ & U & $A_s$ prov & Verif. \\\midrule
{beam_rows}\bottomrule\end{{tabular}}
\section{{Verificacion global}}
Todas las verificaciones superadas: \textbf{{{rep.all_checks_pass}}}
\end{{document}}"""
    return tex.encode()
