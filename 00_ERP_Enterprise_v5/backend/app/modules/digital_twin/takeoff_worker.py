from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import socket
import tempfile
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.core.outbox import enqueue
from backend.app.db.session import get_session_factory
from backend.app.modules.digital_twin.domain.takeoff import run_takeoff

logger = logging.getLogger("digital_twin.takeoff_worker")
MAX_IFC_BYTES = 20_000_000
LEASE_MINUTES = 10
_CATALOG_RANGE_RE = re.compile(
    r"Mínimo=([0-9]+(?:\.[0-9]+)?)\s+Máximo=([0-9]+(?:\.[0-9]+)?)\s+Promedio=([0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
CS05_RULESET_COUNTRIES = {
    "cs05-diagnostic-v1": "CO",
    "cs05-diagnostic-v1-pe": "PE",
}
IFC_BUDGET_RULESET_COUNTRIES = {
    "ifc-budget-proposal-v1-co": "CO",
    "ifc-budget-proposal-v1-pe": "PE",
}


async def _set_tenant(session: AsyncSession, tenant_id: UUID) -> None:
    await session.execute(
        text("SELECT set_config('app.current_tenant_id', :tenant_id, true)"),
        {"tenant_id": str(tenant_id)},
    )


async def _load_catalog(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    country_code: str = "CO",
) -> dict[str, dict[str, Any]]:
    if country_code not in {"CO", "PE"}:
        raise ValueError(f"Unsupported catalog country: {country_code}")
    async with session_factory() as session:
        async with session.begin():
            await _set_tenant(session, tenant_id)
            rows = (await session.execute(text("""
                SELECT m.country_code, m.code, m.name, m.category, m.unit,
                       m.brand_reference, p.id AS price_observation_id,
                       p.unit_price::text AS unit_price, p.currency,
                       p.source_name, p.source_reference, p.observed_on,
                       p.tax_treatment, p.notes
                  FROM construction_materials m
                  LEFT JOIN LATERAL (
                      SELECT o.*
                        FROM construction_material_price_observations o
                       WHERE o.tenant_id = m.tenant_id
                         AND o.material_id = m.id
                         AND o.country_code = m.country_code
                         AND o.region_code IS NULL
                       ORDER BY o.observed_on DESC, o.imported_at DESC
                       LIMIT 1
                  ) p ON true
                 WHERE m.tenant_id = :tenant
                   AND m.country_code = :country_code
                   AND m.active
                 ORDER BY m.code
            """), {"tenant": tenant_id, "country_code": country_code})).mappings().all()
    catalog: dict[str, dict[str, Any]] = {}
    for row in rows:
        match = _CATALOG_RANGE_RE.search(str(row["notes"] or ""))
        minimum = average = maximum = None
        if match:
            minimum, maximum, average = match.groups()
        elif row["unit_price"] is not None:
            minimum = average = maximum = str(row["unit_price"])
        catalog[str(row["code"])] = {
            "country_code": str(row["country_code"]).strip(),
            "code": str(row["code"]),
            "name": str(row["name"]),
            "category": str(row["category"]),
            "unit": str(row["unit"]),
            "brand_reference": row["brand_reference"],
            "line_type": "Material",
            "minimum": minimum,
            "average": average,
            "maximum": maximum,
            "price_observation_id": str(row["price_observation_id"]) if row["price_observation_id"] else None,
            "currency": str(row["currency"] or "COP"),
            "source_name": row["source_name"],
            "source_reference": row["source_reference"],
            "observed_on": row["observed_on"],
            "tax_treatment": str(row["tax_treatment"] or "UNKNOWN"),
            "notes": row["notes"],
        }
    return catalog


def _with_cs05_master_fallback(
    catalog: dict[str, dict[str, Any]],
    country_code: str,
) -> dict[str, dict[str, Any]]:
    if country_code != "CO":
        return catalog
    from backend.app.modules.digital_twin.domain.cs05_budget import load_cs05_master_catalog

    merged = dict(catalog)
    for code, master_price in load_cs05_master_catalog().items():
        observed_price = merged.get(code)
        if observed_price is None or not all(
            observed_price.get(key) is not None
            for key in ("minimum", "average", "maximum")
        ):
            merged[code] = master_price
    return merged


async def _claim_one(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    worker_id: str,
) -> dict[str, Any] | None:
    async with session_factory() as session:
        async with session.begin():
            await _set_tenant(session, tenant_id)
            row = (await session.execute(text(f"""
                SELECT r.id, r.model_version_id, r.cde_document_id,
                       r.input_sha256, r.ruleset_version, f.content, f.size_bytes
                  FROM takeoff_runs r
                  JOIN twin_model_files f
                    ON f.tenant_id = r.tenant_id
                   AND f.model_version_id = r.model_version_id
                 WHERE r.tenant_id = :tenant
                   AND (r.status = 'queued'
                     OR (r.status = 'processing'
                         AND r.locked_at < now() - interval '{LEASE_MINUTES} minutes'))
                 ORDER BY r.created_at, r.id
                 FOR UPDATE OF r SKIP LOCKED
                 LIMIT 1
            """), {"tenant": tenant_id})).mappings().first()
            if not row:
                return None
            job = dict(row)
            await session.execute(text("""
                UPDATE takeoff_runs
                   SET status = 'processing', worker_id = :worker_id,
                       locked_at = now(), attempts = attempts + 1,
                       started_at = COALESCE(started_at, now())
                 WHERE tenant_id = :tenant AND id = :run_id
            """), {"worker_id": worker_id, "tenant": tenant_id, "run_id": job["id"]})
            await session.execute(text("""
                INSERT INTO takeoff_run_events (tenant_id, run_id, event_type, payload)
                VALUES (:tenant, :run_id, 'takeoff.run.processing', CAST(:payload AS jsonb))
            """), {
                "tenant": tenant_id,
                "run_id": job["id"],
                "payload": json.dumps({"worker_id": worker_id}),
            })
    job["tenant_id"] = tenant_id
    job["worker_id"] = worker_id
    return job


async def _mark_failed(
    session_factory: async_sessionmaker[AsyncSession],
    job: dict[str, Any],
    exc: Exception,
) -> None:
    detail = str(exc).replace("\r", " ").replace("\n", " ")[:500]
    async with session_factory() as session:
        async with session.begin():
            await _set_tenant(session, job["tenant_id"])
            result = await session.execute(text("""
                UPDATE takeoff_runs
                   SET status = 'failed', error_code = 'IFC_TAKEOFF_FAILED',
                       error_detail = :detail, locked_at = NULL, worker_id = NULL,
                       completed_at = now()
                 WHERE tenant_id = :tenant AND id = :run_id AND worker_id = :worker_id
            """), {
                "detail": detail,
                "tenant": job["tenant_id"],
                "run_id": job["id"],
                "worker_id": job["worker_id"],
            })
            if result.rowcount != 1:
                return
            payload = {
                "run_id": str(job["id"]),
                "input_sha256": job["input_sha256"],
                "error_code": "IFC_TAKEOFF_FAILED",
            }
            await session.execute(text("""
                INSERT INTO takeoff_run_events (tenant_id, run_id, event_type, payload)
                VALUES (:tenant, :run_id, 'takeoff.run.failed', CAST(:payload AS jsonb))
            """), {"tenant": job["tenant_id"], "run_id": job["id"], "payload": json.dumps(payload)})
            await enqueue(
                session, job["tenant_id"], "takeoff.run.failed", "takeoff_run",
                job["id"], payload, producer="digital_twin.takeoff_worker",
            )


async def _save_result(
    session_factory: async_sessionmaker[AsyncSession],
    job: dict[str, Any],
    output: dict[str, Any],
) -> None:
    tenant_id = job["tenant_id"]
    run_id = job["id"]
    status = "completed_with_warnings" if output["issues"] else "completed"
    async with session_factory() as session:
        async with session.begin():
            await _set_tenant(session, tenant_id)
            await session.execute(text("""
                DELETE FROM takeoff_quantities
                 WHERE tenant_id = :tenant AND run_id = :run_id
            """), {"tenant": tenant_id, "run_id": run_id})
            await session.execute(text("""
                DELETE FROM takeoff_comparisons
                 WHERE tenant_id = :tenant AND run_id = :run_id
            """), {"tenant": tenant_id, "run_id": run_id})
            await session.execute(text("""
                DELETE FROM takeoff_budget_lines
                 WHERE tenant_id = :tenant AND run_id = :run_id
            """), {"tenant": tenant_id, "run_id": run_id})
            insert = text("""
                INSERT INTO takeoff_quantities (
                    tenant_id, run_id, global_id, express_id, entity_class,
                    quantity_code, magnitude, value, unit, method, status, evidence
                ) VALUES (
                    :tenant, :run_id, :global_id, :express_id, :entity_class,
                    :quantity_code, :magnitude, :value, :unit, :method, :status,
                    CAST(:evidence AS jsonb)
                )
            """)
            for start in range(0, len(output["quantities"]), 500):
                batch = output["quantities"][start:start + 500]
                await session.execute(insert, [{
                    "tenant": tenant_id,
                    "run_id": run_id,
                    "global_id": quantity["global_id"],
                    "express_id": quantity["express_id"],
                    "entity_class": quantity["entity_class"],
                    "quantity_code": quantity["quantity_code"],
                    "magnitude": quantity["magnitude"],
                    "value": quantity["value"],
                    "unit": quantity["unit"],
                    "method": quantity["method"],
                    "status": quantity["status"],
                    "evidence": json.dumps(quantity["evidence"], ensure_ascii=False),
                } for quantity in batch])

            comparison_insert = text("""
                INSERT INTO takeoff_comparisons (
                    tenant_id, run_id, global_id, express_id, quantity_code,
                    magnitude, unit, qto_value, geometry_value, relative_delta,
                    threshold, status, reason
                ) VALUES (
                    :tenant, :run_id, :global_id, :express_id, :quantity_code,
                    :magnitude, :unit, :qto_value, :geometry_value, :relative_delta,
                    :threshold, :status, :reason
                )
            """)
            for start in range(0, len(output["comparisons"]), 500):
                batch = output["comparisons"][start:start + 500]
                await session.execute(comparison_insert, [{
                    "tenant": tenant_id,
                    "run_id": run_id,
                    "global_id": comparison["global_id"],
                    "express_id": comparison["express_id"],
                    "quantity_code": comparison["quantity_code"],
                    "magnitude": comparison["magnitude"],
                    "unit": comparison["unit"],
                    "qto_value": comparison["qto_value"],
                    "geometry_value": comparison["geometry_value"],
                    "relative_delta": comparison["relative_delta"],
                    "threshold": comparison["threshold"],
                    "status": comparison["status"],
                    "reason": comparison["reason"],
                } for comparison in batch])

            budget = output.get("budget")
            if budget:
                budget_insert = text("""
                    INSERT INTO takeoff_budget_lines (
                        tenant_id, run_id, line_number, chapter, item, code, product,
                        brand, category, line_type, quantity_status, price_source, country_code, currency,
                        unit, work_quantity, waste_fraction, rounding, purchase_quantity,
                        unit_price_min, unit_price_average, unit_price_max,
                        subtotal_min, subtotal_average, subtotal_max, rule_expression,
                        source_global_ids, price_observation_id, price_source_name,
                        price_source_reference, price_observed_on, tax_treatment, price_notes
                    ) VALUES (
                        :tenant, :run_id, :line_number, :chapter, :item, :code, :product,
                        :brand, :category, :line_type, :quantity_status, :price_source, :country_code, :currency,
                        :unit, :work_quantity, :waste_fraction, :rounding, :purchase_quantity,
                        :unit_price_min, :unit_price_average, :unit_price_max,
                        :subtotal_min, :subtotal_average, :subtotal_max, :rule_expression,
                        CAST(:source_global_ids AS jsonb), :price_observation_id, :price_source_name,
                        :price_source_reference, CAST(:price_observed_on AS date), :tax_treatment, :price_notes
                    )
                """)
                for start in range(0, len(budget["lines"]), 500):
                    batch = budget["lines"][start:start + 500]
                    await session.execute(budget_insert, [{
                        "tenant": tenant_id,
                        "run_id": run_id,
                        **{
                            key: line[key]
                            for key in (
                                "line_number", "chapter", "item", "code", "product",
                                "brand", "category", "line_type", "quantity_status", "price_source",
                                "country_code", "currency", "unit", "work_quantity",
                                "waste_fraction", "rounding", "purchase_quantity",
                                "unit_price_min", "unit_price_average", "unit_price_max",
                                "subtotal_min", "subtotal_average", "subtotal_max",
                                "rule_expression", "price_observation_id",
                                "price_source_name", "price_source_reference",
                                "tax_treatment", "price_notes",
                            )
                        },
                        "source_global_ids": json.dumps(line["source_global_ids"], ensure_ascii=False),
                        "price_observed_on": line["price_observed_on"],
                    } for line in batch])

            payload = {
                "run_id": str(run_id),
                "input_sha256": output["input_sha256"],
                "output_sha256": output["output_sha256"],
                "quantity_count": output["summary"]["quantity_count"],
                "issue_count": output["summary"]["issue_count"],
                "budget_line_count": len(budget["lines"]) if budget else 0,
                "status": status,
            }
            updated = await session.execute(text("""
                UPDATE takeoff_runs
                   SET status = :status, summary = CAST(:summary AS jsonb),
                       issues = CAST(:issues AS jsonb), output_sha256 = :output_sha256,
                       contract_status = :contract_status, costing_status = :costing_status,
                       error_code = NULL, error_detail = NULL, locked_at = NULL,
                       worker_id = NULL, completed_at = now()
                 WHERE tenant_id = :tenant AND id = :run_id AND worker_id = :worker_id
            """), {
                "status": status,
                "summary": json.dumps(output["summary"]),
                "issues": json.dumps(output["issues"], ensure_ascii=False),
                "output_sha256": output["output_sha256"],
                "contract_status": output["contract_status"],
                "costing_status": output["costing_status"],
                "tenant": tenant_id,
                "run_id": run_id,
                "worker_id": job["worker_id"],
            })
            if updated.rowcount != 1:
                raise RuntimeError("takeoff job lease was lost before result persistence")
            await session.execute(text("""
                INSERT INTO takeoff_run_events (tenant_id, run_id, event_type, payload)
                VALUES (:tenant, :run_id, 'takeoff.run.completed', CAST(:payload AS jsonb))
            """), {"tenant": tenant_id, "run_id": run_id, "payload": json.dumps(payload)})
            await enqueue(
                session, tenant_id, "takeoff.run.completed", "takeoff_run",
                run_id, payload, producer="digital_twin.takeoff_worker",
            )


async def process_one(
    session_factory: async_sessionmaker[AsyncSession],
    tenant_id: UUID,
    worker_id: str | None = None,
) -> bool:
    worker = worker_id or f"{socket.gethostname()}:{uuid4()}"
    job = await _claim_one(session_factory, tenant_id, worker)
    if job is None:
        return False
    try:
        content = bytes(job["content"])
        if len(content) > MAX_IFC_BYTES:
            raise ValueError("IFC input exceeds the 20 MB takeoff limit")
        actual_sha256 = hashlib.sha256(content).hexdigest()
        if actual_sha256 != str(job["input_sha256"]).lower():
            raise ValueError("IFC file hash no longer matches the accepted model revision")
        with tempfile.TemporaryDirectory(prefix="ifc-takeoff-") as directory:
            source = Path(directory) / "model.ifc"
            source.write_bytes(content)
            output = await asyncio.to_thread(run_takeoff, source)
            ruleset_version = str(job["ruleset_version"])
            country_code = (
                CS05_RULESET_COUNTRIES.get(ruleset_version)
                or IFC_BUDGET_RULESET_COUNTRIES.get(ruleset_version)
            )
            if country_code:
                catalog = await _load_catalog(session_factory, job["tenant_id"], country_code)
                if ruleset_version == "cs05-diagnostic-v1" and country_code == "CO":
                    catalog = _with_cs05_master_fallback(catalog, country_code)
                if ruleset_version in CS05_RULESET_COUNTRIES:
                    from backend.app.modules.digital_twin.domain.cs05_budget import calculate_cs05_budget

                    budget = await asyncio.to_thread(
                        calculate_cs05_budget, source, catalog, country_code=country_code,
                    )
                    costing_status = "DIAGNOSTIC_PROPOSED"
                else:
                    from backend.app.modules.digital_twin.domain.ifc_budget_proposal import build_ifc_budget_proposal

                    budget = await asyncio.to_thread(
                        build_ifc_budget_proposal, source, output["quantities"], catalog, country_code,
                    )
                    costing_status = "PRELIMINARY_PROPOSED"
                output["budget"] = budget
                output["summary"]["budget"] = json.loads(json.dumps(budget["summary"], default=str))
                output["issues"].extend(budget["alerts"])
                output["summary"]["issue_count"] = len(output["issues"])
                output["costing_status"] = costing_status
                output["output_sha256"] = hashlib.sha256(json.dumps({
                    "takeoff_output_sha256": output["output_sha256"],
                    "budget_output_sha256": budget["output_sha256"],
                }, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        await _save_result(session_factory, job, output)
    except (OSError, RuntimeError, SQLAlchemyError, TypeError, ValueError, UnicodeDecodeError) as exc:
        logger.exception("IFC takeoff failed for run %s", job["id"])
        await _mark_failed(session_factory, job, exc)
    return True


async def _run_forever(session_factory: async_sessionmaker[AsyncSession], tenant_id: UUID, poll_seconds: float) -> None:
    while True:
        if not await process_one(session_factory, tenant_id):
            await asyncio.sleep(poll_seconds)


def _parse_tenants(values: list[str], configured: str) -> list[UUID]:
    raw = values or [part.strip() for part in configured.split(",") if part.strip()]
    try:
        tenants = [UUID(value) for value in raw]
    except ValueError as exc:
        raise ValueError("takeoff worker tenant IDs must be UUIDs") from exc
    if len(set(tenants)) != len(tenants):
        raise ValueError("takeoff worker tenant IDs must be unique")
    return tenants


async def _idle() -> None:
    logger.warning(
        "Sin conjuntos configurados: el worker queda en espera. "
        "Define TAKEOFF_WORKER_TENANT_IDS y vuelve a desplegar."
    )
    await asyncio.Event().wait()


async def _main(tenant_ids: list[UUID], once: bool, poll_seconds: float) -> None:
    session_factory = get_session_factory()
    try:
        if once:
            for tenant_id in tenant_ids:
                await process_one(session_factory, tenant_id)
            return
        await asyncio.gather(*(
            _run_forever(session_factory, tenant_id, poll_seconds)
            for tenant_id in tenant_ids
        ))
    finally:
        from backend.app.db.session import dispose_engine
        await dispose_engine()


def main() -> None:
    parser = argparse.ArgumentParser(description="Tenant-scoped IFC takeoff worker")
    parser.add_argument("--tenant-id", action="append", default=[])
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--poll-seconds", type=float, default=1.0)
    args = parser.parse_args()
    if not 0.1 <= args.poll_seconds <= 60:
        parser.error("--poll-seconds must be between 0.1 and 60")
    tenants = _parse_tenants(args.tenant_id, os.getenv("TAKEOFF_WORKER_TENANT_IDS", ""))
    if not tenants:
        if args.once:
            parser.error("configure TAKEOFF_WORKER_TENANT_IDS or pass --tenant-id")
        asyncio.run(_idle())
        return
    asyncio.run(_main(tenants, args.once, args.poll_seconds))


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    main()
