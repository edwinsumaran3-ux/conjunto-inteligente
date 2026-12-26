from __future__ import annotations

import base64
import ctypes
import gc
import hashlib
import hmac
import io
import json
import logging
import os
import re
import socketserver
import subprocess
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

import ezdxf
import ifcopenshell

from dxf_to_bim_pro import (
    APP_VERSION,
    DEFAULT_RULES,
    build_ifc,
    build_viewer_payload,
    default_storeys,
    embed_conversion_review,
    extract_meshes,
    render_viewer_html,
    storeys_from_dxf,
    unit_scale_to_meters,
    validate_mep_ifc_model,
)
from dxf_preflight import analyze_dxf_document, validate_unit_selection
from dxf_to_ifc import convert_dxf_to_ifc
from pdf_plan_reader import MAX_PDF_BYTES, read_plan_pdf
from sanitation_assessment import build_sanitation_assessment
from conversion_review import (
    add_finding,
    build_markdown_report,
    build_report,
    create_human_approval,
    evaluate_gate,
    new_review,
    review_ifc_file,
    review_geometry,
    review_generated_sensors,
    review_interfloor_beams,
    review_invented_elements,
    review_levels,
    review_openings,
    review_preflight,
    review_scale,
    review_walls,
    sign_report,
    verify_report_signature,
)

try:
    import fcntl
except ImportError:
    fcntl = None

try:
    import resource
except ImportError:
    resource = None

MAX_INPUT_BYTES = 25 * 1024 * 1024
MAX_OUTPUT_BYTES = 100 * 1024 * 1024
MAX_APPROVAL_BYTES = MAX_OUTPUT_BYTES + MAX_INPUT_BYTES
MAX_REPORT_BYTES = 10 * 1024 * 1024
MAX_VIEWER_BYTES = 20 * 1024 * 1024
MAX_DXF_BYTES = 100 * 1024 * 1024
MAX_PLAN_BUNDLE_BYTES = MAX_DXF_BYTES + MAX_PDF_BYTES + 1024 * 1024
CONVERSION_TIMEOUT_SECONDS = 90
DWG2DXF = os.getenv("DWG2DXF_BIN", "/usr/local/bin/dwg2dxf")
TOKEN = os.getenv("DWG_CONVERTER_TOKEN", "")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
_thread_lock = threading.Lock()
_LOCK_PATH = Path(tempfile.gettempdir()) / "cad-converter.lock"
_PLAN_BUNDLE_FILES = {"source.dxf", "reference.pdf"}


def _unpack_plan_bundle(content: bytes) -> tuple[bytes, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            entries = bundle.infolist()
            names = [entry.filename for entry in entries]
            if (
                len(names) != len(set(names))
                or set(names) != _PLAN_BUNDLE_FILES
                or any(
                    entry.is_dir()
                    or entry.flag_bits & 1
                    or entry.external_attr >> 16 & 0o170000 == 0o120000
                    for entry in entries
                )
            ):
                raise ValueError(
                    "El ZIP debe contener solo source.dxf y reference.pdf."
                )
            sizes = {entry.filename: entry.file_size for entry in entries}
            if (
                not 0 < sizes["source.dxf"] <= MAX_DXF_BYTES
                or not 0 < sizes["reference.pdf"] <= MAX_PDF_BYTES
                or sum(sizes.values()) > MAX_DXF_BYTES + MAX_PDF_BYTES
                or any(
                    entry.compress_size == 0 and entry.file_size > 0
                    or entry.compress_size > 0
                    and entry.file_size / entry.compress_size > 100
                    for entry in entries
                )
            ):
                raise ValueError("El ZIP de planos excede los límites permitidos.")
            dxf_content = bundle.read("source.dxf")
            pdf_content = bundle.read("reference.pdf")
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError("El paquete de planos no es un ZIP válido.") from exc
    if not pdf_content.startswith(b"%PDF-"):
        raise ValueError("reference.pdf no tiene una firma PDF válida.")
    return dxf_content, pdf_content


@contextmanager
def _conversion_slot():
    """One conversion at a time, across threads or forked request processes.

    A file lock is released by the kernel if the process holding it is killed
    (for example by the out-of-memory killer), so the slot cannot stay taken.
    """
    if fcntl is None:
        with _thread_lock:
            yield
        return
    with open(_LOCK_PATH, "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        yield


def _release_memory() -> None:
    """Free parsed CAD/IFC object graphs and hand the pages back to the OS."""
    gc.collect()
    try:
        ctypes.CDLL(None).malloc_trim(0)
    except (OSError, AttributeError, TypeError):
        pass  # malloc_trim only exists with glibc


def create_server(address: tuple[str, int]) -> HTTPServer:
    """Serve each request in its own process where the OS can fork.

    The memory a conversion used goes back to the system when its process exits,
    and the listening process stays free to accept health checks.
    """
    if not hasattr(os, "fork"):
        return ThreadingHTTPServer(address, Handler)

    class ForkingHTTPServer(socketserver.ForkingMixIn, HTTPServer):
        pass

    return ForkingHTTPServer(address, Handler)


def _looks_like_dxf(content: bytes) -> bool:
    return (
        b"SECTION" in content[:65536]
        and b"ENTITIES" in content
        and content.rstrip().endswith(b"EOF")
    )


def _warning_count(stderr_path: Path) -> int:
    with stderr_path.open("rb") as stderr:
        return sum(1 for line in stderr if line.lstrip().startswith(b"Warning:"))


def _inferred_window_summary(conversion_stats: dict) -> dict:
    count = int(conversion_stats.get("inferred_window_symbol_count", 0))
    cut_count = int(conversion_stats.get("inferred_window_cut_count", 0))
    return {
        "count": count,
        "source_entity_count": conversion_stats.get(
            "inferred_window_source_entity_count", 0,
        ),
        "height_m": 1.20,
        "sill_height_m": 0.90,
        "opening_cut_in_walls": cut_count == count,
        "cut_count": cut_count,
        "uncut_count": count - cut_count,
        "status": "INFERRED_REQUIRES_REVIEW",
    }


def _approver_identity(token: str) -> str | None:
    if not token:
        return None
    raw_mapping = os.getenv("CAD_APPROVER_TOKENS_JSON", "")
    if not raw_mapping:
        raise RuntimeError("CAD_APPROVER_TOKENS_JSON no está configurado.")
    try:
        mapping = json.loads(raw_mapping)
    except json.JSONDecodeError as exc:
        raise RuntimeError("CAD_APPROVER_TOKENS_JSON no contiene JSON válido.") from exc
    if not isinstance(mapping, dict) or not mapping:
        raise RuntimeError("CAD_APPROVER_TOKENS_JSON debe mapear tokens individuales a nombres.")
    for known_token, name in mapping.items():
        if (
            not isinstance(known_token, str)
            or not known_token.strip()
            or not isinstance(name, str)
            or not name.strip()
        ):
            raise RuntimeError("La lista de aprobadores configurada no es válida.")
        if hmac.compare_digest(token, known_token):
            return name.strip()
    return None


def _approval_store_path() -> Path:
    raw_path = os.getenv("CAD_APPROVAL_STORE", "")
    if not raw_path:
        raise RuntimeError("CAD_APPROVAL_STORE no está configurado.")
    configured = Path(raw_path)
    if not configured.is_absolute():
        raise RuntimeError("CAD_APPROVAL_STORE debe ser una ruta absoluta del volumen persistente.")
    resolved = configured.resolve()
    temporary_root = Path(tempfile.gettempdir()).resolve()
    try:
        common_root = Path(os.path.commonpath((str(resolved), str(temporary_root))))
    except ValueError:
        common_root = None
    if common_root == temporary_root or resolved == Path(resolved.anchor):
        raise RuntimeError("CAD_APPROVAL_STORE no puede apuntar a almacenamiento temporal o a la raíz.")
    return resolved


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

    def _reply_json(self, status: int, value: dict) -> None:
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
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
        # One conversion at a time keeps memory bounded; GET /health is not blocked.
        with _conversion_slot():
            self._handle_post()

    def _handle_post(self) -> None:
        if self.path not in {
            "/convert", "/convert-ifc", "/convert-ifc-pro",
            "/convert-ifc-pro-with-plan", "/preflight", "/approve",
        }:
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
            if content_length > MAX_APPROVAL_BYTES:
                self._reply(413, "approval bundle exceeds limit")
                return
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/zip":
                self._reply(415, "approval requires the original conversion ZIP bundle")
                return
            try:
                approver = _approver_identity(
                    self.headers.get("X-Approver-Token", ""),
                )
                approval_dir = _approval_store_path()
            except RuntimeError as exc:
                logging.error("Human approval is not configured: %s", exc)
                self._reply(503, "Human approval is not configured for persistent storage and named approvers.")
                return
            if approver is None:
                self._reply(403, "approver token is not authorized")
                return
            content = self.rfile.read(content_length)
            if len(content) != content_length:
                self._reply(400, "incomplete approval bundle")
                return
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as bundle:
                    entries = bundle.infolist()
                    names = [entry.filename for entry in entries]
                    allowed_names = {
                        "model.ifc", "viewer.html", "report.json", "report.md",
                        "approval.json",
                    }
                    if (
                        len(names) != len(set(names))
                        or not {"model.ifc", "report.json", "approval.json"} <= set(names)
                        or any(name not in allowed_names for name in names)
                        or any(entry.flag_bits & 1 for entry in entries)
                    ):
                        self._reply(400, "invalid approval bundle contents")
                        return
                    model_info = bundle.getinfo("model.ifc")
                    report_info = bundle.getinfo("report.json")
                    if (
                        not 0 < model_info.file_size <= MAX_OUTPUT_BYTES
                        or not 0 < report_info.file_size <= MAX_REPORT_BYTES
                        or any(
                            entry.file_size < 0
                            or (
                                entry.filename == "viewer.html"
                                and entry.file_size > MAX_VIEWER_BYTES
                            )
                            for entry in entries
                        )
                        or sum(entry.file_size for entry in entries)
                        > MAX_OUTPUT_BYTES + MAX_REPORT_BYTES + MAX_VIEWER_BYTES
                    ):
                        self._reply(413, "approval bundle content exceeds size limits")
                        return
                    ifc_content = bundle.read("model.ifc")
                    report_content = bundle.read("report.json")
                    approval_content = bundle.read("approval.json")
            except (zipfile.BadZipFile, KeyError, OSError, RuntimeError):
                self._reply(400, "approval bundle is not a valid conversion ZIP")
                return
            try:
                report = json.loads(report_content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._reply(400, "conversion report is not valid UTF-8 JSON")
                return
            try:
                approval_request = json.loads(approval_content.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._reply(400, "approval decisions are not valid UTF-8 JSON")
                return
            if not isinstance(approval_request, dict):
                self._reply(400, "approval decisions must be a JSON object")
                return
            if not isinstance(report, dict) or not verify_report_signature(report, TOKEN):
                self._reply(403, "conversion report signature is invalid")
                return
            conversion_report = report.get("conversion_review")
            if not isinstance(conversion_report, dict):
                self._reply(400, "conversion report is missing its review record")
                return
            actual_hash = hashlib.sha256(ifc_content).hexdigest()
            if conversion_report.get("ifc_sha256") != actual_hash:
                self._reply(409, "El hash del IFC no coincide con el informe firmado.")
                return
            report_hash = hashlib.sha256(report_content).hexdigest()
            report_version = conversion_report.get("header", {}).get("converter_version")
            if (
                approval_request.get("ifc_sha256") != actual_hash
                or approval_request.get("report_sha256") != report_hash
                or approval_request.get("report_version") != report_version
            ):
                self._reply(409, "Las decisiones no corresponden a este IFC y su informe.")
                return
            gate_data = conversion_report.get("gate", {})
            verifications = conversion_report.get("verifications", {})
            findings = conversion_report.get("findings", [])
            if (
                not isinstance(gate_data, dict)
                or not isinstance(verifications, dict)
                or not isinstance(findings, list)
                or any(not isinstance(finding, dict) for finding in findings)
            ):
                self._reply(400, "conversion review structure is invalid")
                return
            pending_findings = [
                finding for finding in findings
                if finding.get("final_status") == "PENDIENTE"
            ]
            pending_ids = {
                finding.get("id") for finding in pending_findings
                if isinstance(finding.get("id"), str) and finding.get("id")
            }
            decisions = approval_request.get("decisions")
            if not isinstance(decisions, list):
                self._reply(400, "approval decisions must be a list")
                return
            decision_ids = set()
            for decision in decisions:
                if (
                    not isinstance(decision, dict)
                    or decision.get("decision") != "ACCEPT_AS_IS"
                    or not isinstance(decision.get("finding_id"), str)
                    or not isinstance(decision.get("justification"), str)
                    or not decision["justification"].strip()
                    or len(decision["justification"]) > 2000
                ):
                    self._reply(400, "each decision needs a finding id and justification")
                    return
                finding_id = decision["finding_id"]
                if finding_id in decision_ids or finding_id not in pending_ids:
                    self._reply(409, "approval decisions contain duplicate or unknown findings")
                    return
                decision_ids.add(finding_id)
            if (
                gate_data.get("state") != "LISTO_PARA_REVISION"
                or pending_ids
                or gate_data.get("pending_findings") != len(pending_ids)
                or decision_ids != pending_ids
                or any(
                    finding.get("severity") == "BLOQUEANTE"
                    for finding in pending_findings
                )
                or set(verifications) != {
                    "ifc_opens",
                    "ifc4_schema",
                    "unique_global_ids",
                    "elements_contained_in_storeys",
                    "door_window_opening_relations",
                    "ifc_class_counts",
                    "maximum_height_matches_levels",
                    "no_generated_elements_for_official",
                }
                or any(status != "pass" for status in verifications.values())
            ):
                self._reply(409, "El IFC tiene bloqueos o verificaciones sin aprobar.")
                return
            if not isinstance(report_version, str) or not report_version:
                self._reply(400, "conversion report version is missing")
                return
            approval_path = approval_dir / f"{actual_hash}.approval.json"
            try:
                approval = create_human_approval(
                    str(approval_path),
                    approver,
                    report_version,
                    ifc_content,
                    report_hash,
                    decisions,
                )
            except OSError as exc:
                logging.error("Unable to persist human approval: %s", exc)
                self._reply(500, "human approval could not be persisted")
                return
            approval_review = {
                "source": conversion_report["header"],
                "findings": conversion_report["findings"],
                "verifications": conversion_report["verifications"],
                "ifc_sha256": actual_hash,
                "report_sha256": report_hash,
                "approval": approval,
            }
            response = {
                **approval,
                "quality_gate": evaluate_gate(approval_review),
            }
            self._reply_json(201, response)
            return
        plan_bundle = self.path == "/convert-ifc-pro-with-plan"
        limit = (
            MAX_PLAN_BUNDLE_BYTES if plan_bundle
            else MAX_DXF_BYTES
            if self.path in {"/convert-ifc", "/convert-ifc-pro", "/preflight"}
            else MAX_INPUT_BYTES
        )
        if content_length > limit:
            self._reply(413, "input exceeds conversion limit")
            return

        with tempfile.TemporaryDirectory(prefix="dwg-convert-") as directory:
            workdir = Path(directory)
            source = workdir / (
                "upload.dxf"
                if self.path in {
                    "/convert-ifc", "/convert-ifc-pro",
                    "/convert-ifc-pro-with-plan", "/preflight",
                }
                else "upload.dwg"
            )
            target = workdir / "converted.dxf"
            stderr_path = workdir / "converter.stderr"
            uploaded_content = self.rfile.read(content_length)
            if len(uploaded_content) != content_length:
                self._reply(400, "incomplete input")
                return
            reference_pdf = None
            if plan_bundle:
                if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/zip":
                    self._reply(415, "plan conversion requires an application/zip bundle")
                    return
                try:
                    content, reference_pdf = _unpack_plan_bundle(uploaded_content)
                except ValueError as exc:
                    self._reply(422, str(exc))
                    return
            else:
                content = uploaded_content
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

            if self.path in {"/convert-ifc-pro", "/convert-ifc-pro-with-plan"}:
                try:
                    document = ezdxf.readfile(str(source))
                    storeys = default_storeys()
                    unit_override = self.headers.get("X-Unit-Override", "header")
                    roof_configuration = self.headers.get("X-Roof-Configuration", "none")
                    unit_selection_mode = self.headers.get(
                        "X-Unit-Selection-Mode", "automatic",
                    )
                    auto_completion = self.headers.get("X-Auto-Completion", "false").lower() == "true"
                    source_filename = self.headers.get("X-Filename", "source.dxf")
                    if unit_selection_mode not in {"automatic", "manual", "declared"}:
                        self._reply(400, "invalid unit selection mode")
                        return
                    preflight_report = analyze_dxf_document(document, source_filename, content)
                    try:
                        unit_override = validate_unit_selection(
                            preflight_report, unit_override, unit_selection_mode,
                        )
                    except ValueError as exc:
                        self._reply(409, str(exc))
                        return
                    conversion_review = new_review(content, source_filename)
                    review_preflight(preflight_report, conversion_review)
                    pdf_reference = (
                        read_plan_pdf(reference_pdf, "reference.pdf")
                        if reference_pdf is not None
                        else None
                    )
                    if pdf_reference is not None:
                        conversion_review["reference_pdf"] = pdf_reference
                        add_finding(
                            conversion_review,
                            "PDF-REFERENCE-001",
                            "PDF area schedule reference",
                            "ALTA",
                            {"filename": "reference.pdf", "handle": None, "layer": None},
                            "El PDF fue leído como referencia; las áreas extraídas no sustituyen la geometría DXF ni están aprobadas para presupuesto.",
                            {
                                "sha256": pdf_reference["sha256"],
                                "area_schedule": pdf_reference["area_schedule"],
                                "ocr_status": pdf_reference["ocr_status"],
                            },
                            "ASUMIDO_REQUIERE_CONFIRMACION",
                            None,
                            pdf_reference["area_schedule"],
                            "PENDIENTE",
                        )
                    scale_decision = review_scale(
                        document,
                        conversion_review,
                        preflight_report,
                        unit_override,
                        unit_selection_mode,
                    )
                    unit_override = scale_decision["unit_override"]
                    storeys = storeys_from_dxf(document, storeys)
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
                        conversion_review["blocked"] = True
                        conversion_review["summary"]["entities_read"] = len(document.modelspace())
                        add_finding(
                            conversion_review,
                            "CONVERSION-BLOCKED-001",
                            "conversion",
                            "BLOQUEANTE",
                            {"entity": "modelspace", "layer": None, "handle": None},
                            "No se encontró geometría BIM compatible para producir el IFC.",
                            {"entities_read": len(document.modelspace())},
                            "SIN_ACCION",
                            None,
                            None,
                            "PENDIENTE",
                        )
                        self._reply_json(422, build_report(conversion_review))
                        return
                    conversion_review["summary"] = {
                        "entities_read": len(document.modelspace()),
                        "elements_created": len(records),
                    }
                    review_geometry(conversion_stats, conversion_review)
                    review_walls(document, records, conversion_review, conversion_stats)
                    review_openings(records, conversion_stats, conversion_review)
                    review_levels(storeys, conversion_review)
                    review_invented_elements(records, conversion_review)
                    review_interfloor_beams(conversion_stats, conversion_review)
                    # Read what the report still needs, then release the parsed DXF and
                    # the upload buffer: together they are the largest objects here.
                    source_dxf_version = document.dxfversion
                    source_units_code = int(document.header.get("$INSUNITS", 0) or 0)
                    source_entity_count = len(document.modelspace())
                    unit_scale = unit_scale_to_meters(document, unit_override)
                    document = content = reference_pdf = uploaded_content = None
                    _release_memory()
                    output_path = workdir / "pro.ifc"
                    ifc_info = build_ifc(
                        records,
                        storeys,
                        "DXF BIM Pro",
                        "Conjunto Inteligente",
                        "Conjunto Inteligente",
                        str(output_path),
                        twin=(
                            self.headers.get("X-Generate-Twin-Sensors", "")
                            .strip()
                            .lower()
                            == "true"
                        ),
                    )
                    review_generated_sensors(
                        ifc_info.get("sensors", []),
                        conversion_review,
                    )
                    # Parse the IFC once: ifcopenshell does not give back the memory
                    # of a closed file, so every extra open adds to the peak.
                    model = ifcopenshell.open(str(output_path))
                    review_ifc_file(
                        str(output_path), conversion_review, records, storeys, model=model,
                    )
                    embed_conversion_review(str(output_path), conversion_review, model=model)
                    review_ifc_file(
                        str(output_path), conversion_review, records, storeys, model=model,
                    )
                    output = output_path.read_bytes()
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
                        "reference_pdf": pdf_reference,
                        "source_dxf_version": source_dxf_version,
                        "source_units_code": source_units_code,
                        "unit_override": unit_override,
                        "unit_selection_mode": unit_selection_mode,
                        "roof_configuration": roof_configuration,
                        "unit_scale_to_meters": unit_scale,
                        "unit_decision": {
                            "status": (
                                "AUTO_SELECTED_FROM_DIMENSION_EVIDENCE"
                                if unit_selection_mode == "automatic" and unit_override != "header"
                                else "AUTO_FALLBACK_TO_DECLARED_UNIT"
                                if unit_selection_mode == "automatic"
                                else "USER_SELECTED_OVERRIDE"
                                if unit_selection_mode == "manual" and unit_override != "header"
                                else "HEADER_USED"
                            ),
                            "selected_interpretation": unit_override,
                            "factor_to_meters": unit_scale,
                            "selection_mode": unit_selection_mode,
                            "automatic_selection_applied": (
                                unit_selection_mode == "automatic"
                                and unit_override != "header"
                            ),
                            "evidence_source": scale_decision["source"],
                            "confidence": scale_decision["confidence"],
                        },
                        "source_entity_count": source_entity_count,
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
                            "Las alturas, materiales y relaciones requieren revisión profesional; los sensores virtuales, si se habilitan, no representan equipos físicos verificados.",
                            "Los grupos MEP y sus trazados/componentes, cuando se autogeneran, son conceptuales y no están habilitados para control.",
                            "El IFC es un borrador; los elementos autogenerados requieren revisión profesional antes de construcción o control.",
                        ],
                    }
                    if pdf_reference is not None:
                        report["warnings"].append(
                            "El cuadro del PDF se adjunta como referencia; debe cotejarse profesionalmente y no altera cantidades IFC."
                        )
                    review_report = build_report(conversion_review)
                    report["conversion_review"] = review_report
                    report["quality"] = review_report["gate"]["state"]
                    report["quality_gate"] = {
                        **review_report["gate"],
                        "pending_count": review_report["gate"]["pending_findings"],
                        "opening_association_review_required": conversion_stats.get(
                            "wall_openings_review_required", [],
                        ),
                        "opening_association_review_required_count": conversion_stats.get(
                            "wall_openings_review_required_count", 0,
                        ),
                        "opening_details_truncated": review_report["openings"].get(
                            "details_truncated", False,
                        ),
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
                        inferred_windows = _inferred_window_summary(conversion_stats)
                        report["inferred_windows"] = inferred_windows
                        report["warnings"].append(
                            f"Se infirieron {inferred_window_count} paneles de ventana desde símbolos 2D; "
                            f"{inferred_windows['cut_count']} con vano cortado y "
                            f"{inferred_windows['uncut_count']} sin corte confirmado; "
                            "antepecho y altura asumidos (0,90 m y 1,20 m), requieren revisión."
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
                        elif inferred_slabs.get("status") == (
                            "NOT_GENERATED_INSUFFICIENT_STOREY_WALLS"
                        ):
                            report["warnings"].append(
                                "Se solicitó generar losas residenciales, pero no se identificaron "
                                "muros asignados a dos o más plantas; no se inventó una losa entre pisos."
                            )
                    inferred_beams = conversion_stats.get("inferred_interfloor_beams")
                    if inferred_beams:
                        report["inferred_interfloor_beams"] = inferred_beams
                        if inferred_beams.get("candidate_spans"):
                            report["warnings"].append(
                                "La alineación de columnas produjo tramos candidatos de vigas entre "
                                "niveles; no se crearon porque falta validar su trazado en el plano "
                                "estructural y confirmar la sección."
                            )
                        if inferred_beams.get("skipped_opening_conflicts"):
                            report["warnings"].append(
                                "Se omitieron vigas inferidas que habrían invadido puertas; revise "
                                "las aberturas y el apoyo estructural con un profesional."
                            )
                    inferred_roof_beams = conversion_stats.get("inferred_roof_beams")
                    if inferred_roof_beams:
                        report["inferred_roof_beams"] = inferred_roof_beams
                        if inferred_roof_beams.get("generated"):
                            report["warnings"].append(
                                "Se generaron vigas conceptuales para la cubierta a partir de la "
                                "huella de los muros superiores; geometría, secciones y conexiones "
                                "sin diseñar. Solo para visualización y revisión profesional; no "
                                "aptas para construcción ni costos."
                            )
                        if inferred_roof_beams.get("skipped_opening_conflicts"):
                            report["warnings"].append(
                                "Se omitieron vigas inferidas que habrían invadido puertas; revise "
                                "las aberturas y el apoyo estructural con un profesional."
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
                    report["review_hmac"] = sign_report(report, TOKEN)
                except (OSError, RuntimeError, ValueError, ezdxf.DXFError) as exc:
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
                    bundle.writestr(
                        "report.md",
                        build_markdown_report(conversion_review).encode("utf-8"),
                    )
                payload = archive.getvalue()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(len(payload)))
                engine = "ezdxf-1.4.5+IfcOpenShell-0.9.0+BIMPro-" + APP_VERSION
                if unit_override != "header":
                    engine += f"+units-{unit_override}"
                engine += f"+unit-selection-{unit_selection_mode}"
                engine += f"+roof-{roof_configuration}"
                if pdf_reference is not None:
                    engine += f"+pdf-{pdf_reference['sha256'][:12]}"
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
    create_server(("0.0.0.0", 8080)).serve_forever()
