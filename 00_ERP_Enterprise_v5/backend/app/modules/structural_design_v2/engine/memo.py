"""Memoria de calculo - machine-readable JSON + human LaTeX report."""
from __future__ import annotations
import json
from ..schemas import EngineeringReport, DesignRequest


def memo_json(req: DesignRequest, rep: EngineeringReport) -> bytes:
    doc = {
        "document": "MEMORIA DE CALCULO ESTRUCTURAL",
        "project_id": str(req.project_id),
        "revision": req.revision,
        "codes": {
            "rc": req.code,
            "jurisdictional_compliance": "NOT_ESTABLISHED",
            "nsr10_compliant": False,
            "loads": "ASCE 7-22 combinations (preliminary, verify locally)",
            "seismic": "NOT_CALCULATED",
            "wind": "NOT_CALCULATED",
            "foundation": "ACI 318-19 Ch.13 (preliminary, geotechnical checks incomplete)",
        },
        "materials": req.material.model_dump(),
        "load_combinations": rep.model_dump()["combos"],
        "beam_design": rep.model_dump()["beams"],
        "column_design": rep.model_dump()["columns"],
        "foundation_design": rep.model_dump()["footings"],
        "mep_conflicts": rep.model_dump()["mep_conflicts"],
        "verification": {
            "implemented_preliminary_checks_pass": rep.all_checks_pass,
            "warnings": rep.warnings,
            "disclaimer": ("Documento generado asistido por IA. Requiere firma de "
                           "ingeniero estructural habilitado antes de construccion "
                           "o tramite de licencia. Las comprobaciones no son un diseno "
                           "completo ni habilitan construccion. Estado: DRAFT."),
        },
    }
    return json.dumps(doc, indent=2, ensure_ascii=False).encode()


def memo_tex(req: DesignRequest, rep: EngineeringReport) -> bytes:
    beam_rows = "\n".join(
        f"{b.beam_id} & {b.span_m:.2f} & {b.mu_knm:.1f} & {b.phi_mn_knm:.1f} & "
        f"{b.utilization:.2f} & {b.as_prov_cm2:.1f} & {'OK' if b.ok else 'FALLA'} \\\\"
        for b in rep.beams)
    warning_rows = "\n".join(r"\item " + warning for warning in rep.warnings)
    tex = rf"""\documentclass[11pt]{{article}}
\usepackage[utf8]{{inputenc}}\usepackage{{booktabs,geometry}}
\geometry{{margin=2.2cm}}\title{{Memoria de Calculo Estructural - {req.project_id}}}
\author{{Generacion asistida por IA - PENDIENTE FIRMA PROFESIONAL}}
\begin{{document}}\maketitle
\section*{{Advertencia}}
ESTADO: DRAFT. Este documento requiere revision y firma de un ingeniero
estructural habilitado (D.T.O./COPNIA segun jurisdiccion) antes de construir
o tramitar licencia. Las comprobaciones aqui incluidas son preliminares,
no equivalen al diseno estructural completo y no habilitan construccion.
\section{{Alcance y limitaciones}}
No se calculan sismo ni viento. Las columnas solo tienen una comprobacion
axial simplificada: no hay flexocompresion, esbeltez ni P-Delta. Las zapatas
no incluyen asentamientos, longitud de desarrollo ni diseno por momentos.
Confirme la norma y los parametros aplicables a la jurisdiccion del proyecto.
\section{{Cargas y combinaciones preliminares}}
D={req.loads.dead_load_kpa} kPa,\quad L={req.loads.live_load_kpa} kPa,\quad
Lr={req.loads.roof_live_kpa} kPa
\section{{Diseno de vigas (ACI 318-19)}}
\begin{{tabular}}{{lrrrrrr}}\toprule
ID & L(m) & $M_u$ & $\phi M_n$ & U & $A_s$ prov & Verif. \\\midrule
{beam_rows}\bottomrule\end{{tabular}}
\section{{Comprobaciones preliminares implementadas}}
Las comprobaciones implementadas pasan: \textbf{{{rep.all_checks_pass}}}.
Esto no implica cumplimiento global, aprobacion profesional ni permiso para construir.
\begin{{itemize}}
{warning_rows}
\end{{itemize}}
\end{{document}}"""
    return tex.encode()
