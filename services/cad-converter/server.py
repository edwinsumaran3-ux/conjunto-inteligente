from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import logging
import os
import re
import subprocess
import tempfile
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import ezdxf
import ifcopenshell

from dxf_to_bim_pro import (
    APP_VERSION,
    DEFAULT_RULES,
    build_ifc,
    build_viewer_payload,
    default_storeys,
    extract_meshes,
    render_viewer_html,
    storeys_from_dxf,
    unit_scale_to_meters,
    validate_mep_ifc_model,
)
from dxf_preflight import analyze_dxf_document, validate_unit_selection
from dxf_to_ifc import convert_dxf_to_ifc
from sanitation_assessment import build_sanitation_assessment
from conversion_review import create_human_approval

try:
    import resource
except ImportError:
    resource = None

MAX_INPUT_BYTES = 25 * 1024 * 1024
MAX_OUTPUT_BYTES = 100 * 1024 * 1024
MAX_DXF_BYTES = 100 * 1024 * 1024
CONVERSION_TIMEOUT_SECONDS = 90
DWG2DXF = os.getenv("DWG2DXF_BIN", "/usr/local/bin/dwg2dxf")
TOKEN = os.getenv("DWG_CONVERTER_TOKEN", "")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _looks_like_dxf(content: bytes) -> bool:
    return (
        b"SECTION" in content[:65536]
        and b"ENTITIES" in content
        and content.rstrip().endswith(b"EOF")
    )


def _warning_count(stderr_path: Path) -> int:
    with stderr_path.open("rb") as stderr:
        return sum(1 for line in stderr if line.lstrip().startswith(b"Warning:"))


def _limit_child_resources() -> None:
    if resource is None:
        return
    resource.setrlimit(resource.RLIMIT_CPU, (CONVERSION_TIMEOUT_SECONDS, CONVERSION_TIMEOUT_SECONDS))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


class Handler(BaseHTTPRequestHandler):
    server_version = "CADConverter"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        logging.info("converter request: " + fmt, *args)

    def _reply(self, status: int, message: str) -> None:
        body = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def do_GET(self) -> None:
        if self.path != "/health":
            self._reply(404, "not found")
            return
        self._reply(200, "ok")

    def do_POST(self) -> None:
        if self.path not in {"/convert", "/convert-ifc", "/convert-ifc-pro", "/preflight", "/approve"}:
            self._reply(404, "not found")
            return
        if not TOKEN or not hmac.compare_digest(self.headers.get("X-Worker-Token", ""), TOKEN):
            self._reply(401, "unauthorized")
            return
        if self.headers.get("Transfer-Encoding"):
            self._reply(411, "content length required")
            return
        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self._reply(411, "content length required")
            return
        if content_length <= 0:
            self._reply(400, "empty input")
            return
        if self.path == "/approve":
            content = self.rfile.read(content_length)
            try:
                request_data = json.loads(content.decode("utf-8"))
                who = str(request_data["who"]).strip()
                report_version = str(request_data["report_version"])
                ifc_sha256 = str(request_data["ifc_sha256"]).lower()
                ifc_path = str(request_data["ifc_path"])
            except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
                self._reply(400, "invalid approval payload")
                return
            try:
                actual_hash = hashlib.sha256(Path(ifc_path).read_bytes()).hexdigest()
            except OSError:
                self._reply(404, "approved IFC not found")
                return
            if actual_hash != ifc_sha256:
                self._reply(409, "El hash del IFC no coincide con el archivo aprobado.")
                return
            approval_dir = Path(os.getenv("CAD_APPROVAL_STORE", "/tmp/cad-approvals"))
            approval_dir.mkdir(parents=True, exist_ok=True)
            approval_path = approval_dir / f"{actual_hash}.approval.json"
            approval = create_human_approval(
                str(approval_path), who, report_version, ifc_path,
            )
            payload = json.dumps(approval, ensure_ascii=False).encode("utf-8")
            self.send_response(201)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(payload)
            self.close_connection = True
            return
        limit = MAX_DXF_BYTES if self.path in {"/convert-ifc", "/convert-ifc-pro", "/preflight"} else MAX_INPUT_BYTES
        if content_length > limit:
            self._reply(413, "input exceeds conversion limit")
            return

        with tempfile.TemporaryDirectory(prefix="dwg-convert-") as directory:
            workdir = Path(directory)
            source = workdir / (
                "upload.dxf"
                if self.path in {"/convert-ifc", "/convert-ifc-pro", "/preflight"}
                else "upload.dwg"
            )
            target = workdir / "converted.dxf"
            stderr_path = workdir / "converter.stderr"
            content = self.rfile.read(content_length)
            if len(content) != content_length:
                self._reply(400, "incomplete input")
                return
            source.write_bytes(content)

            if self.path == "/preflight":
                try:
                    document = ezdxf.readfile(str(source))
                    report = analyze_dxf_document(
                        document,
                        self.headers.get("X-Filename", "source.dxf"),
                        content,
                    )
                except (OSError, ezdxf.DXFError, ValueError) as exc:
                    self._reply(422, f"No fue posible analizar el DXF: {exc}")
                    return
                payload = json.dumps(report, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("X-Preflight-Status", report["status"])
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)
                self.close_connection = True
                return

            if self.path == "/convert-ifc-pro":
                try:
                    document = ezdxf.readfile(str(source))
                    storeys = default_storeys()
                    unit_override = self.headers.get("X-Unit-Override", "header")
                    roof_configuration = self.headers.get("X-Roof-Configuration", "none")
                    unit_selection_mode = self.headers.get("X-Unit-Selection-Mode", "manual")
                    auto_completion = self.headers.get("X-Auto-Completion", "false").lower() == "true"
                    source_filename = self.headers.get("X-Filename", "source.dxf")
                    if unit_selection_mode not in {"automatic", "manual", "declared"}:
                        self._reply(400, "invalid unit selection mode")
                        return
                    preflight_report = analyze_dxf_document(document, source_filename, content)
                    storeys = storeys_from_dxf(document, storeys)
                    try:
                        validate_unit_selection(
                            preflight_report, unit_override, unit_selection_mode,
                        )
                    except ValueError as exc:
                        self._reply(409, str(exc))
                        return
                    conversion_stats = {}
                    records = extract_meshes(
                        document,
                        DEFAULT_RULES,
                        storeys,
                        unit_override,
                        conversion_stats,
                        roof_configuration=roof_configuration,
                        source_filename=source_filename,
                        source_sha256=preflight_report["source"]["sha256"],
                        auto_completion=auto_completion,
                    )
                    if not records:
                        self._reply(422, "No se encontró geometría BIM compatible.")
                        return
                    output_path = workdir / "pro.ifc"
                    ifc_info = build_ifc(
                        records,
                        storeys,
                        "DXF BIM Pro",
                        "Conjunto Inteligente",
                        "Conjunto Inteligente",
                        str(output_path),
                        twin=True,
                    )
                    output = output_path.read_bytes()
                    model = ifcopenshell.open(str(output_path))
                    sensors = ifc_info.get("sensors", [])
                    spaces = ifc_info.get("spaces", [])
                    mep_system_proposals = ifc_info.get("mep_system_proposals", [])
                    mep_validation = validate_mep_ifc_model(
                        model, mep_system_proposals,
                    )
                    geo, meta = build_viewer_payload(records, storeys, sensors, "DXF BIM Pro")
                    viewer_html = render_viewer_html(geo, meta, "DXF BIM Pro")
                    report = {
                        "status": "DRAFT",
                        "quality": "NEEDS_REVIEW" if preflight_report["status"] == "NEEDS_REVIEW" else "REVIEW_REQUIRED",
                        "source_filename": source_filename,
                        "source_sha256": preflight_report["source"]["sha256"],
                        "processed_at_utc": datetime.now(timezone.utc).isoformat(),
                        "converter_version": APP_VERSION,
                        "preflight": preflight_report,
                        "source_dxf_version": document.dxfversion,
                        "source_units_code": int(document.header.get("$INSUNITS", 0) or 0),
                        "unit_override": unit_override,
                        "unit_selection_mode": unit_selection_mode,
                        "roof_configuration": roof_configuration,
                        "unit_scale_to_meters": unit_scale_to_meters(document, unit_override),
                        "unit_decision": {
                            "status": (
                                "AUTO_SELECTED_FROM_DIMENSION_EVIDENCE"
                                if unit_selection_mode == "automatic" and unit_override != "header"
                                else "USER_SELECTED_OVERRIDE"
                                if unit_selection_mode == "manual" and unit_override != "header"
                                else "HEADER_USED"
                            ),
                            "selected_interpretation": unit_override,
                            "factor_to_meters": unit_scale_to_meters(document, unit_override),
                            "selection_mode": unit_selection_mode,
                            "automatic_selection_applied": unit_selection_mode == "automatic",
                        },
                        "source_entity_count": len(document.modelspace()),
                        "converted_entity_count": len(records),
                        "ifc_entity_count": len(model.by_type("IfcRoot")),
                        "sensor_count": len(sensors),
                        "space_count": len(spaces),
                        "mep_system_proposals": mep_system_proposals,
                        "ifc_mep_validation": mep_validation,
                        "auto_completion": conversion_stats.get(
                            "auto_completion", {"status": "NOT_APPLICABLE"},
                        ),
                        "viewer_bytes": len(viewer_html.encode("utf-8")),
                        "warnings": [
                            "La geometría y clasificación fueron inferidas desde DXF.",
                            "Las alturas, materiales, relaciones y sensores requieren revisión profesional.",
                            "Los grupos MEP y sus trazados/componentes, cuando se autogeneran, son conceptuales y no están habilitados para control.",
                            "El IFC es un borrador; los elementos autogenerados requieren revisión profesional antes de construcción o control.",
                        ],
                    }
                    pending_count = len(conversion_stats.get("wall_openings_unapplied", []))
                    pending_count += len(
                        conversion_stats.get("wall_openings_review_required", []),
                    )
                    pending_count += (
                        1 if conversion_stats.get("auto_completion", {}).get(
                            "status"
                        ) == "GENERATED_CONCEPTUAL_REVIEW_REQUIRED"
                        else 0
                    )
                    report["quality_gate"] = {
                        "state": "BORRADOR" if pending_count or preflight_report["status"] == "NEEDS_REVIEW" else "LISTO_PARA_REVISION",
                        "pending_count": pending_count,
                        "opening_association_review_required": conversion_stats.get(
                            "wall_openings_review_required", [],
                        ),
                        "requires_professional_review": True,
                        "control_ready": False,
                    }
                    if report["auto_completion"]["status"] == "GENERATED_CONCEPTUAL_REVIEW_REQUIRED":
                        report["warnings"].append(
                            "Se generó automáticamente un perfil residencial conceptual con espacios, "
                            "puertas, ventanas, elementos estructurales y trazados/componentes MEP; "
                            "las dimensiones y ubicaciones deben validarse contra planos aprobados."
                        )
                    report["classification_summary"] = {
                        "excluded_entity_count": conversion_stats.get("excluded_entity_count", 0),
                        "preserved_generic_geometry_count": conversion_stats.get(
                            "preserved_generic_geometry_count", 0,
                        ),
                        "excluded_entity_reason_counts": conversion_stats.get("excluded_entity_reason_counts", {}),
                        "excluded_entities": conversion_stats.get("excluded_entities", []),
                        "excluded_entities_truncated": conversion_stats.get("excluded_entities_truncated", False),
                    }
                    preserved_generic_geometry = report["classification_summary"][
                        "preserved_generic_geometry_count"
                    ]
                    if preserved_generic_geometry:
                        report["warnings"].append(
                            f"Se conservaron {preserved_generic_geometry} entidades de capas M-* "
                            "como geometría genérica para no descartarlas; su disciplina y función "
                            "requieren clasificación."
                        )
                    inferred_window_count = conversion_stats.get("inferred_window_symbol_count", 0)
                    if inferred_window_count:
                        report["inferred_windows"] = {
                            "count": inferred_window_count,
                            "source_entity_count": conversion_stats.get(
                                "inferred_window_source_entity_count", 0,
                            ),
                            "height_m": 1.20,
                            "sill_height_m": 0.90,
                            "opening_cut_in_walls": False,
                            "status": "INFERRED_REQUIRES_REVIEW",
                        }
                        report["warnings"].append(
                            f"Se infirieron {inferred_window_count} paneles de ventana desde símbolos 2D; "
                            "antepecho y altura asumidos (0,90 m y 1,20 m), sin corte de vanos en muros."
                        )
                    if report["classification_summary"]["excluded_entity_count"]:
                        report["warnings"].append(
                            f"Se excluyeron {report['classification_summary']['excluded_entity_count']} entidades; "
                            "el desglose y la trazabilidad están en classification_summary."
                        )
                    takeoff = meta["takeoff"]
                    report["takeoff_summary"] = {
                        "status": takeoff["status"],
                        "element_count": takeoff["element_count"],
                        "material_specified_count": takeoff["material_specified_count"],
                        "volume_measured_count": takeoff["volume_measured_count"],
                        "by_category": takeoff["by_category"],
                    }
                    report["sanitation_assessment"] = build_sanitation_assessment(
                        preflight_report,
                        records,
                        report["classification_summary"],
                        report["unit_decision"],
                        roof_configuration,
                        report["takeoff_summary"],
                        report["mep_system_proposals"],
                    )
                    report["warnings"].append(
                        "El takeoff descargable contiene estimaciones geométricas preliminares, "
                        "no cantidades de compra, presupuesto ni diseño de refuerzo."
                    )
                    detached_ancillary = conversion_stats.get("detached_ancillary_count", 0)
                    if detached_ancillary:
                        report["detached_ancillary_count"] = detached_ancillary
                        report["warnings"].append(
                            f"Se conservaron {detached_ancillary} elementos de mobiliario/ventanas "
                            "fuera de la envolvente de muros; verifique su ubicación."
                        )
                    unlabelled_geometry = conversion_stats.get("unlabelled_geometry_excluded", 0)
                    if unlabelled_geometry:
                        report["unlabelled_geometry_excluded"] = unlabelled_geometry
                        report["warnings"].append(
                            f"Se excluyeron {unlabelled_geometry} elementos de un grupo de muros "
                            "sin etiqueta de planta; revise el DXF original para confirmar la exclusión."
                        )
                    outside_building = conversion_stats.get("geometry_outside_building_excluded", 0)
                    if outside_building:
                        report["geometry_outside_building_excluded"] = outside_building
                        report["warnings"].append(
                            f"Se excluyeron {outside_building} elementos fuera de la envolvente de muros "
                            "para evitar geometría aislada; el DXF original no se modificó."
                        )
                    unattached_windows = conversion_stats.get("unattached_windows_excluded", 0)
                    if unattached_windows:
                        report["unattached_windows_excluded"] = unattached_windows
                        report["warnings"].append(
                            f"Se excluyeron {unattached_windows} ventanas sin asociación a muros "
                            "para evitar fragmentos aislados; revise el DXF original."
                        )
                    unclassified = conversion_stats.get("unclassified_geometry_excluded", 0)
                    if unclassified:
                        report["unclassified_geometry_excluded"] = unclassified
                        report["unclassified_layers"] = conversion_stats.get("unclassified_layers", [])
                        report["warnings"].append(
                            f"Se excluyeron {unclassified} elementos de capas sin clasificar como BIM "
                            "para evitar geometría ajena a la edificación; el DXF original no se modificó."
                        )
                    inferred_roof = conversion_stats.get("inferred_roof")
                    if inferred_roof:
                        report["inferred_roof"] = inferred_roof
                        if inferred_roof.get("generated"):
                            if roof_configuration == "residential-slabs-015":
                                report["warnings"].append(
                                    "La losa transitable de azotea es provisional, con impermeabilización, "
                                    "estructura, pendientes y drenaje sin diseñar; costos pendientes de "
                                    "presupuesto aprobado y referencia de mercado fechada. No usar para "
                                    "construcción ni como costo aprobado."
                                )
                            else:
                                report["warnings"].append(
                                    "Se generó una cubierta provisional a dos aguas con pendiente asumida "
                                    f"de {inferred_roof.get('pitch_percent')}%; estructura, material y drenaje "
                                    "sin diseñar. No usar para construcción ni costos."
                                )
                    inferred_slabs = conversion_stats.get("inferred_interfloor_slabs")
                    if inferred_slabs:
                        report["inferred_interfloor_slabs"] = inferred_slabs
                        if inferred_slabs.get("generated"):
                            report["warnings"].append(
                                "La losa entre pisos es una geometría provisional de 0,15 m; diseño "
                                "estructural, refuerzo, especificación y costos están pendientes."
                            )
                    if len({record.storey for record in records}) > 1:
                        report["warnings"].append(
                            "La asignación y alineación de plantas inferidas deben cotejarse con los planos fuente."
                        )
                    if unit_override != "header":
                        report["warnings"].append(
                            "Se aplicó una escala de unidades explícita que debe cotejarse con las cotas del plano."
                        )
                    if preflight_report["layer_analysis"]["ambiguous_layer_names"]:
                        report["warnings"].append(
                            "Hay capas semánticamente ambiguas; sus entidades no confirmadas se excluyeron del IFC."
                        )
                except (OSError, ValueError, ezdxf.DXFError) as exc:
                    logging.warning("DXF-to-IFC-Pro conversion failed: %s", exc)
                    self._reply(422, "No fue posible generar el IFC Pro.")
                    return
                if len(output) > MAX_OUTPUT_BYTES:
                    self._reply(422, "converted IFC is too large")
                    return
                report_json = json.dumps(report, ensure_ascii=True, separators=(",", ":")).encode("ascii")
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                    bundle.writestr("model.ifc", output)
                    bundle.writestr("viewer.html", viewer_html.encode("utf-8"))
                    bundle.writestr("report.json", report_json)
                payload = archive.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(payload)))
                engine = "ezdxf-1.4.5+IfcOpenShell-0.9.0+BIMPro-" + APP_VERSION
                if unit_override != "header":
                    engine += f"+units-{unit_override}"
                engine += f"+unit-selection-{unit_selection_mode}"
                engine += f"+roof-{roof_configuration}"
                self.send_header("X-Conversion-Engine", engine)
                self.send_header("X-Conversion-Status", report["status"])
                self.send_header("X-Conversion-Quality", report["quality"])
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(payload)
                self.close_connection = True
                return

            if self.path == "/convert-ifc":
                try:
                    output, report = convert_dxf_to_ifc(
                        content, self.headers.get("X-Filename", "source.dxf"),
                    )
                except ValueError as exc:
                    self._reply(422, str(exc))
                    return
                if len(output) > MAX_OUTPUT_BYTES:
                    self._reply(422, "converted IFC is too large")
                    return
                report_json = json.dumps(report, ensure_ascii=True, separators=(",", ":")).encode("ascii")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-step")
                self.send_header("Content-Length", str(len(output)))
                self.send_header("X-Conversion-Engine", "ezdxf-1.4.5+IfcOpenShell-0.9.0")
                self.send_header("X-Conversion-Status", report["status"])
                self.send_header("X-Conversion-Quality", report["quality"])
                self.send_header("X-Conversion-Report", base64.b64encode(report_json).decode("ascii"))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(output)
                self.close_connection = True
                return

            try:
                with stderr_path.open("wb") as stderr:
                    result = subprocess.run(
                        [DWG2DXF, "-o", str(target), str(source)],
                        cwd=workdir,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=stderr,
                        timeout=CONVERSION_TIMEOUT_SECONDS,
                        check=False,
                        env={
                            "HOME": str(workdir),
                            "LANG": "C.UTF-8",
                            "PATH": "/usr/local/bin:/usr/bin:/bin",
                            "TMPDIR": str(workdir),
                        },
                        preexec_fn=_limit_child_resources if resource is not None else None,
                    )
            except subprocess.TimeoutExpired:
                logging.warning("LibreDWG conversion timed out")
                self._reply(504, "conversion timed out")
                return
            except OSError:
                logging.exception("LibreDWG conversion could not be started")
                self._reply(503, "converter unavailable")
                return

            if result.returncode != 0 or not target.is_file():
                logging.warning("LibreDWG conversion failed with exit code %s", result.returncode)
                self._reply(422, "conversion failed")
                return
            output_size = target.stat().st_size
            if output_size <= 0 or output_size > MAX_OUTPUT_BYTES:
                self._reply(422, "converted file is empty or too large")
                return
            output = target.read_bytes()
            if not _looks_like_dxf(output):
                self._reply(422, "converter output is not a valid DXF")
                return

            warning_count = _warning_count(stderr_path)
            self.send_response(200)
            self.send_header("Content-Type", "application/dxf")
            self.send_header("Content-Length", str(len(output)))
            self.send_header("X-Conversion-Engine", "LibreDWG-0.14")
            self.send_header("X-Conversion-Warnings", str(warning_count))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(output)
            self.close_connection = True


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("DWG_CONVERTER_TOKEN must be configured")
    HTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
