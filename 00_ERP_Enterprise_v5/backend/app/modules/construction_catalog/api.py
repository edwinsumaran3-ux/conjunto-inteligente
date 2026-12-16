from __future__ import annotations

import base64
import binascii
import hashlib
import json
from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.modules.construction_catalog.imports import (
    MAX_IMPORT_BYTES,
    parse_construction_catalog_workbook,
    parse_tabular_file,
)
from backend.app.modules.tax.application.tax_determination_service import TaxDeterminationService

router = APIRouter(prefix="/construction", tags=["construction-materials"])


class MaterialInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    country_code: Literal["CO", "PE"]
    code: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=300)
    category: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=40)
    brand_reference: str | None = Field(default=None, max_length=200)


class PriceObservationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    country_code: Literal["CO", "PE"]
    region_code: str | None = Field(default=None, max_length=32)
    currency: Literal["COP", "PEN"]
    unit_price: Decimal = Field(gt=0, max_digits=20, decimal_places=6)
    source_type: Literal["PUBLIC_INDEX", "SUPPLIER_QUOTE", "MANUAL"]
    source_name: str = Field(min_length=1, max_length=240)
    source_url: str | None = Field(default=None, max_length=2000)
    source_reference: str | None = Field(default=None, max_length=240)
    observed_on: date
    valid_until: date | None = None
    tax_treatment: Literal["INCLUDED", "EXCLUDED", "UNKNOWN"]
    tax_code: str | None = Field(default=None, max_length=80)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_price_metadata(self) -> "PriceObservationInput":
        expected_currency = {"CO": "COP", "PE": "PEN"}[self.country_code]
        if self.currency != expected_currency:
            raise ValueError(f"{self.country_code} observations must use {expected_currency}")
        if self.valid_until is not None and self.valid_until < self.observed_on:
            raise ValueError("valid_until cannot precede observed_on")
        return self


class MaterialSelectionInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    material_id: UUID | None = None
    not_applicable: bool = False
    selection_note: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def require_material_or_not_applicable(self) -> "MaterialSelectionInput":
        if (self.material_id is None) != self.not_applicable:
            raise ValueError("select a material or explicitly set not_applicable=true")
        return self


class TabularImportInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    filename: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1, max_length=14_000_000)
    dry_run: bool = True


class CostIndexObservationInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    country_code: Literal["CO", "PE"]
    source_name: str = Field(min_length=1, max_length=240)
    source_url: str | None = Field(default=None, max_length=2000)
    series_code: str = Field(min_length=1, max_length=120)
    series_name: str = Field(min_length=1, max_length=300)
    region_code: str | None = Field(default=None, max_length=32)
    reference_period: date
    index_value: Decimal = Field(gt=0, max_digits=20, decimal_places=8)
    base_period: str | None = Field(default=None, max_length=80)
    published_on: date | None = None

    @model_validator(mode="after")
    def validate_period(self) -> "CostIndexObservationInput":
        if self.reference_period.day != 1:
            raise ValueError("reference_period must be the first day of a month")
        return self


def _tenant_id(auth: AuthContext) -> UUID:
    return UUID(auth.tenant_id)


def _decode_upload(body: TabularImportInput) -> bytes:
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="IMPORT_CONTENT_MUST_BE_VALID_BASE64") from exc
    if not content:
        raise HTTPException(status_code=422, detail="IMPORT_FILE_EMPTY")
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="IMPORT_FILE_EXCEEDS_10_MIB")
    return content


def _parse_upload(body: TabularImportInput, required: set[str], allowed: set[str]):
    try:
        content = _decode_upload(body)
        rows = parse_tabular_file(body.filename, content, required, allowed)
    except OverflowError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return content, rows


async def _create_import_batch(
    session: AsyncSession,
    tenant: UUID,
    user: UUID,
    kind: Literal["PRICE", "COST_INDEX"],
    filename: str,
    content: bytes,
    row_count: int,
    source_name: str | None = None,
) -> UUID:
    batch = (
        await session.execute(
            text("""
                INSERT INTO construction_price_import_batches
                    (tenant_id, import_kind, file_sha256, filename, source_name, row_count, imported_by)
                VALUES (:tenant, :kind, :sha256, :filename, :source_name, :row_count, :user)
                ON CONFLICT (tenant_id, import_kind, file_sha256) DO NOTHING
                RETURNING id
            """),
            {
                "tenant": tenant,
                "kind": kind,
                "sha256": hashlib.sha256(content).hexdigest(),
                "filename": filename,
                "source_name": source_name,
                "row_count": row_count,
                "user": user,
            },
        )
    ).scalar_one_or_none()
    if batch is None:
        raise HTTPException(status_code=409, detail="IMPORT_FILE_ALREADY_PROCESSED")
    return batch


@router.post("/materials", status_code=201)
async def create_material(
    body: MaterialInput,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    row = (
        await session.execute(
            text("""
                INSERT INTO construction_materials
                    (tenant_id, country_code, code, name, category, unit, brand_reference, created_by)
                VALUES (:tenant, :country, :code, :name, :category, :unit, :brand_reference, :user)
                ON CONFLICT (tenant_id, country_code, code) DO NOTHING
                RETURNING id, country_code, code, name, category, unit, brand_reference, active, created_at
            """),
            {
                "tenant": _tenant_id(auth),
                "country": body.country_code,
                "code": body.code,
                "name": body.name,
                "category": body.category,
                "unit": body.unit,
                "brand_reference": body.brand_reference,
                "user": UUID(auth.user_id),
            },
        )
    ).mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=409, detail="MATERIAL_CODE_ALREADY_EXISTS")
    return dict(row)


@router.post("/materials/catalog/import")
async def import_construction_catalog(
    body: TabularImportInput,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    try:
        content = _decode_upload(body)
        rows = parse_construction_catalog_workbook(body.filename, content)
    except OverflowError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    tenant = _tenant_id(auth)
    codes = sorted({row["material_code"] for _, row in rows})
    countries = sorted({row["country_code"] for _, row in rows})
    existing_rows = (
        await session.execute(
            text("""
                SELECT id, country_code, code, name, category, unit, brand_reference
                FROM construction_materials
                WHERE tenant_id=:tenant
                  AND country_code::text = ANY(CAST(:countries AS text[]))
                  AND code = ANY(CAST(:codes AS text[]))
            """),
            {"tenant": tenant, "countries": countries, "codes": codes},
        )
    ).mappings().all()
    existing = {
        (row["country_code"].strip(), row["code"]): dict(row)
        for row in existing_rows
    }

    conflicts = []
    for _, item in rows:
        registered = existing.get((item["country_code"], item["material_code"]))
        if registered is None:
            continue
        brand_conflict = (
            registered["brand_reference"] is not None
            and item["brand_reference"] is not None
            and registered["brand_reference"] != item["brand_reference"]
        )
        if (
            registered["name"] != item["name"]
            or registered["category"] != item["category"]
            or registered["unit"] != item["unit"]
            or brand_conflict
        ):
            conflicts.append(f'{item["country_code"]}:{item["material_code"]}')

    file_sha256 = hashlib.sha256(content).hexdigest()
    existing_batch = (
        await session.execute(
            text("""
                SELECT id, row_count
                FROM construction_price_import_batches
                WHERE tenant_id=:tenant AND import_kind='PRICE' AND file_sha256=:sha256
            """),
            {"tenant": tenant, "sha256": file_sha256},
        )
    ).mappings().one_or_none()
    prior_by_code = {}
    price_mismatches = []
    already_reconciled = None
    if existing_batch:
        already_reconciled = (
            await session.execute(
                text("""
                    SELECT rows_reconciled
                    FROM construction_catalog_reconciliations
                    WHERE tenant_id=:tenant AND import_batch_id=:batch
                """),
                {"tenant": tenant, "batch": existing_batch["id"]},
            )
        ).mappings().one_or_none()
        if already_reconciled:
            return {
                "dry_run": body.dry_run,
                "already_imported": True,
                "already_reconciled": True,
                "import_batch_id": str(existing_batch["id"]),
                "rows_reconciled": already_reconciled["rows_reconciled"],
                "file_sha256": file_sha256,
                "idempotent_replay": True,
            }
        prior_rows = (
            await session.execute(
                text("""
                    SELECT m.country_code, m.code, p.unit_price::text AS unit_price,
                           p.source_type, p.source_name
                    FROM construction_material_price_observations p
                    JOIN construction_materials m
                      ON m.tenant_id=p.tenant_id AND m.id=p.material_id
                    WHERE p.tenant_id=:tenant AND p.import_batch_id=:batch
                """),
                {"tenant": tenant, "batch": existing_batch["id"]},
            )
        ).mappings().all()
        prior_by_code = {
            (row["country_code"].strip(), row["code"]): dict(row)
            for row in prior_rows
        }
        for _, item in rows:
            prior = prior_by_code.get((item["country_code"], item["material_code"]))
            if prior is None or Decimal(prior["unit_price"]) != item["average"]:
                price_mismatches.append(
                    f'{item["country_code"]}:{item["material_code"]}'
                )
        if (
            int(existing_batch["row_count"]) != len(rows)
            or len(prior_rows) != len(rows)
        ):
            price_mismatches.append("IMPORT_BATCH_ROW_COUNT")

    if body.dry_run:
        if existing_batch:
            can_reconcile = not price_mismatches and not conflicts
            return {
                "dry_run": True,
                "already_imported": True,
                "needs_metadata_reconciliation": can_reconcile,
                "can_import": can_reconcile,
                "rows_total": len(rows),
                "rows_reconcilable": len(rows) if can_reconcile else 0,
                "rows_invalid": len(price_mismatches),
                "conflicting_prices": price_mismatches[:50],
                "conflicting_materials": conflicts[:50],
                "import_batch_id": str(existing_batch["id"]),
                "file_sha256": file_sha256,
            }
        return {
            "dry_run": True,
            "file_sha256": file_sha256,
            "rows_total": len(rows),
            "materials_existing": len(existing),
            "materials_to_create": len(rows) - len(existing),
            "rows_invalid": len(conflicts),
            "can_import": not conflicts,
            "conflicting_materials": conflicts[:50],
            "observed_period": min(item["observed_on"] for _, item in rows).isoformat(),
            "countries": dict(Counter(item["country_code"] for _, item in rows)),
        }
    if existing_batch:
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "CATALOG_MATERIAL_CONFLICTS",
                    "conflicting_materials": conflicts[:50],
                    "conflict_count": len(conflicts),
                },
            )
        if price_mismatches:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "EXISTING_CATALOG_IMPORT_DOES_NOT_MATCH_SOURCE",
                    "batch_rows": int(existing_batch["row_count"]),
                    "observation_rows": len(prior_by_code),
                    "price_mismatches": price_mismatches[:50],
                },
            )
        brand_updates = []
        observation_updates = []
        for _, item in rows:
            material = existing.get((item["country_code"], item["material_code"]))
            if material is None:
                raise HTTPException(status_code=409, detail="CATALOG_MATERIALS_NOT_REGISTERED")
            if item["brand_reference"]:
                brand_updates.append({
                    "tenant": tenant,
                    "country": item["country_code"],
                    "code": item["material_code"],
                    "brand_reference": item["brand_reference"],
                })
            observation_updates.append({
                "tenant": tenant,
                "material": material["id"],
                "country": item["country_code"],
                "batch": existing_batch["id"],
                "currency": item["currency"],
                "source_name": item["source_name"],
                "source_reference": item["source_reference"],
                "observed_on": item["observed_on"],
                "tax_code": item["tax_code"],
                "notes": item["notes"],
            })
        if brand_updates:
            await session.execute(
                text("""
                    UPDATE construction_materials
                    SET brand_reference=:brand_reference
                    WHERE tenant_id=:tenant AND country_code=:country AND code=:code
                      AND brand_reference IS NULL
                """),
                brand_updates,
            )
        await session.execute(
            text("""
                UPDATE construction_material_price_observations
                SET region_code=NULL, currency=:currency, source_type='PUBLIC_INDEX',
                    source_name=:source_name, source_url=NULL,
                    source_reference=:source_reference, observed_on=:observed_on,
                    valid_until=NULL, tax_treatment='INCLUDED', tax_code=:tax_code,
                    notes=:notes
                WHERE tenant_id=:tenant AND material_id=:material
                  AND country_code=:country AND import_batch_id=:batch
            """),
            observation_updates,
        )
        source_types = sorted({row["source_type"] for row in prior_by_code.values()})
        source_names = sorted({row["source_name"] for row in prior_by_code.values()})
        await session.execute(
            text("""
                INSERT INTO construction_catalog_reconciliations
                    (tenant_id, import_batch_id, file_sha256, rows_reconciled,
                     previous_source_types, previous_source_names, reconciled_by, note)
                VALUES
                    (:tenant, :batch, :sha256, :rows, CAST(:source_types AS jsonb),
                     CAST(:source_names AS jsonb), :user, :note)
            """),
            {
                "tenant": tenant,
                "batch": existing_batch["id"],
                "sha256": file_sha256,
                "rows": len(rows),
                "source_types": json.dumps(source_types),
                "source_names": json.dumps(source_names),
                "user": UUID(auth.user_id),
                "note": (
                    "Reconciled provenance, product references, tax metadata, and source month "
                    "against the exact workbook hash; existing unit prices were verified unchanged."
                ),
            },
        )
        return {
            "dry_run": False,
            "already_imported": True,
            "reconciled": True,
            "import_batch_id": str(existing_batch["id"]),
            "rows_reconciled": len(rows),
            "unit_prices_changed": 0,
            "file_sha256": file_sha256,
            "observed_period": min(item["observed_on"] for _, item in rows).isoformat(),
            "countries": dict(Counter(item["country_code"] for _, item in rows)),
        }
    if conflicts:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "CATALOG_MATERIAL_CONFLICTS",
                "conflicting_materials": conflicts[:50],
                "conflict_count": len(conflicts),
            },
        )

    batch_id = await _create_import_batch(
        session,
        tenant,
        UUID(auth.user_id),
        "PRICE",
        body.filename,
        content,
        len(rows),
        "Construction product catalog; row-level source retained in each observation",
    )
    material_params = [{
        "tenant": tenant,
        "country": item["country_code"],
        "code": item["material_code"],
        "name": item["name"],
        "category": item["category"],
        "unit": item["unit"],
        "brand_reference": item["brand_reference"],
        "user": UUID(auth.user_id),
    } for _, item in rows]
    await session.execute(
        text("""
            INSERT INTO construction_materials
                (tenant_id, country_code, code, name, category, unit, brand_reference, created_by)
            VALUES
                (:tenant, :country, :code, :name, :category, :unit, :brand_reference, :user)
            ON CONFLICT (tenant_id, country_code, code) DO UPDATE
               SET brand_reference = COALESCE(
                   construction_materials.brand_reference, EXCLUDED.brand_reference
               )
        """),
        material_params,
    )
    registered = (
        await session.execute(
            text("""
                SELECT id, country_code, code
                FROM construction_materials
                WHERE tenant_id=:tenant
                  AND country_code::text = ANY(CAST(:countries AS text[]))
                  AND code = ANY(CAST(:codes AS text[]))
                  AND active
            """),
            {"tenant": tenant, "countries": countries, "codes": codes},
        )
    ).mappings().all()
    material_ids = {
        (row["country_code"].strip(), row["code"]): row["id"]
        for row in registered
    }
    if len(material_ids) != len(rows):
        raise HTTPException(status_code=409, detail="CATALOG_MATERIALS_NOT_REGISTERED")

    observations = []
    for import_row_number, item in rows:
        observations.append({
            "tenant": tenant,
            "material": material_ids[(item["country_code"], item["material_code"])],
            "country": item["country_code"],
            "currency": item["currency"],
            "price": item["average"],
            "source_type": item["source_type"],
            "source_name": item["source_name"],
            "source_reference": item["source_reference"],
            "observed_on": item["observed_on"],
            "tax_treatment": item["tax_treatment"],
            "tax_code": item["tax_code"],
            "notes": item["notes"],
            "user": UUID(auth.user_id),
            "batch": batch_id,
            "row_number": import_row_number,
        })
    await session.execute(
        text("""
            INSERT INTO construction_material_price_observations
                (tenant_id, material_id, country_code, currency, unit_price,
                 source_type, source_name, source_reference, observed_on, tax_treatment,
                 tax_code, notes, imported_by, import_batch_id, import_row_number)
            VALUES
                (:tenant, :material, :country, :currency, :price,
                 :source_type, :source_name, :source_reference, :observed_on, :tax_treatment,
                 :tax_code, :notes, :user, :batch, :row_number)
        """),
        observations,
    )
    return {
        "dry_run": False,
        "import_batch_id": str(batch_id),
        "file_sha256": hashlib.sha256(content).hexdigest(),
        "materials_registered": len(material_ids),
        "price_observations_imported": len(observations),
        "observed_period": min(item["observed_on"] for _, item in rows).isoformat(),
        "countries": dict(Counter(item["country_code"] for _, item in rows)),
        "price_basis": "average unit price; minimum/maximum retained in observation notes",
        "source_type": "PUBLIC_INDEX",
    }


@router.post("/materials/import")
async def import_material_prices(
    body: TabularImportInput,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    required = {
        "material_code", "country_code", "currency", "unit_price",
        "source_type", "source_name", "observed_on", "tax_treatment",
    }
    allowed = required | {
        "region_code", "source_url", "source_reference", "valid_until",
        "tax_code", "notes",
    }
    content, rows = _parse_upload(body, required, allowed)
    validated = []
    errors = []
    for row_number, raw in rows:
        values = dict(raw)
        material_code = values.pop("material_code", None)
        if not isinstance(material_code, str) or not material_code:
            errors.append({"row": row_number, "errors": ["material_code is required"]})
            continue
        try:
            observation = PriceObservationInput.model_validate(values)
        except ValidationError as exc:
            errors.append({
                "row": row_number,
                "errors": [
                    f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                    for error in exc.errors()
                ],
            })
            continue
        validated.append((row_number, material_code, observation))

    tenant = _tenant_id(auth)
    codes = sorted({code for _, code, _ in validated})
    countries = sorted({observation.country_code for _, _, observation in validated})
    materials = []
    if codes:
        materials = (
            await session.execute(
                text("""
                    SELECT id, code, country_code
                    FROM construction_materials
                    WHERE tenant_id=:tenant
                      AND code = ANY(CAST(:codes AS text[]))
                      AND country_code = ANY(CAST(:countries AS text[]))
                      AND active
                """),
                {"tenant": tenant, "codes": codes, "countries": countries},
            )
        ).mappings().all()
    material_ids = {(row["country_code"].strip(), row["code"]): row["id"] for row in materials}

    ready = []
    for row_number, code, observation in validated:
        material_id = material_ids.get((observation.country_code, code))
        if material_id is None:
            errors.append({
                "row": row_number,
                "errors": [f"active material {code!r} is not registered for {observation.country_code}"],
            })
        else:
            ready.append((row_number, material_id, observation))

    if body.dry_run:
        return {
            "dry_run": True,
            "file_sha256": hashlib.sha256(content).hexdigest(),
            "rows_total": len(rows),
            "rows_valid": len(ready),
            "rows_invalid": len(errors),
            "can_import": bool(ready) and not errors,
            "errors": errors,
        }
    if errors:
        raise HTTPException(
            status_code=422,
            detail={"code": "IMPORT_HAS_INVALID_ROWS", "rows_invalid": len(errors), "errors": errors},
        )
    if not ready:
        raise HTTPException(status_code=422, detail="IMPORT_HAS_NO_VALID_ROWS")

    batch_id = await _create_import_batch(
        session, tenant, UUID(auth.user_id), "PRICE", body.filename, content, len(ready)
    )
    params = []
    for row_number, material_id, observation in ready:
        params.append({
            "tenant": tenant,
            "material": material_id,
            "country": observation.country_code,
            "region": observation.region_code,
            "currency": observation.currency,
            "price": observation.unit_price,
            "source_type": observation.source_type,
            "source_name": observation.source_name,
            "source_url": observation.source_url,
            "source_reference": observation.source_reference,
            "observed_on": observation.observed_on,
            "valid_until": observation.valid_until,
            "tax_treatment": observation.tax_treatment,
            "tax_code": observation.tax_code,
            "notes": observation.notes,
            "user": UUID(auth.user_id),
            "batch": batch_id,
            "row_number": row_number,
        })
    await session.execute(
        text("""
            INSERT INTO construction_material_price_observations
                (tenant_id, material_id, country_code, region_code, currency, unit_price,
                 source_type, source_name, source_url, source_reference, observed_on, valid_until,
                 tax_treatment, tax_code, notes, imported_by, import_batch_id, import_row_number)
            VALUES
                (:tenant, :material, :country, :region, :currency, :price,
                 :source_type, :source_name, :source_url, :source_reference, :observed_on, :valid_until,
                 :tax_treatment, :tax_code, :notes, :user, :batch, :row_number)
        """),
        params,
    )
    return {
        "dry_run": False,
        "import_batch_id": str(batch_id),
        "file_sha256": hashlib.sha256(content).hexdigest(),
        "rows_imported": len(ready),
    }


@router.get("/materials")
async def list_materials(
    country_code: Literal["CO", "PE"],
    region_code: str | None = Query(default=None, max_length=32),
    search: str | None = Query(default=None, min_length=1, max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    filters = ["m.tenant_id = :tenant", "m.country_code = :country", "m.active"]
    params = {
        "tenant": _tenant_id(auth),
        "country": country_code,
        "region": region_code,
        "limit": limit,
        "offset": offset,
    }
    if search:
        filters.append("(m.name ILIKE :pattern OR m.code ILIKE :pattern OR m.category ILIKE :pattern)")
        params["pattern"] = f"%{search}%"
    where = " AND ".join(filters)
    rows = (
        await session.execute(
            text(f"""
                SELECT m.id, m.country_code, m.code, m.name, m.category, m.unit,
                       m.brand_reference, m.active,
                       p.id AS price_observation_id, p.unit_price::text AS unit_price, p.currency, p.source_type,
                       p.source_name, p.source_url, p.source_reference, p.observed_on,
                       p.valid_until, p.tax_treatment, p.tax_code, p.region_code, p.notes,
                       CASE
                         WHEN p.id IS NULL THEN 'NO_OBSERVATION'
                         WHEN p.valid_until IS NULL THEN 'VALIDITY_UNKNOWN'
                         WHEN p.valid_until < CURRENT_DATE THEN 'EXPIRED'
                         ELSE 'WITHIN_VALIDITY'
                       END AS price_status
                FROM construction_materials m
                LEFT JOIN LATERAL (
                    SELECT o.*
                    FROM construction_material_price_observations o
                    WHERE o.tenant_id = m.tenant_id
                      AND o.material_id = m.id
                      AND o.country_code = :country
                      AND o.region_code IS NOT DISTINCT FROM :region
                    ORDER BY o.observed_on DESC, o.imported_at DESC
                    LIMIT 1
                ) p ON true
                WHERE {where}
                ORDER BY m.category, m.name, m.code
                LIMIT :limit OFFSET :offset
            """),
            params,
        )
    ).mappings().all()
    return [dict(row) for row in rows]


@router.get("/price-sources")
async def price_sources():
    return [
        {
            "country_code": "CO",
            "name": "DANE ICOCED",
            "source_url": "https://www.dane.gov.co/index.php/estadisticas-por-tema/precios-y-costos/indice-de-costos-de-la-construccion-de-edificaciones-icoced",
            "data_kind": "CONSTRUCTION_COST_INDEX",
            "direct_feed_verified": False,
            "limitations": "Índice de costos, no cotización minorista por unidad. Descarga/API/licencia automatizable no verificada en esta sesión; importar archivo y conservar periodo/geografía.",
        },
        {
            "country_code": "PE",
            "name": "INEI Informes de precios e IPC",
            "source_url": "https://www.gob.pe/institucion/inei/colecciones/6033-informes-de-precios",
            "data_kind": "CONSUMER_PRICE_INDEX",
            "direct_feed_verified": False,
            "limitations": "La colección consultada publica informes de IPC general; no se verificó en ella una serie de precios unitarios de materiales de construcción.",
        },
    ]


@router.post("/cost-indices/import")
async def import_cost_indices(
    body: TabularImportInput,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    required = {
        "country_code", "source_name", "series_code", "series_name",
        "reference_period", "index_value",
    }
    allowed = required | {
        "source_url", "region_code", "base_period", "published_on",
    }
    content, rows = _parse_upload(body, required, allowed)
    ready = []
    errors = []
    for row_number, raw in rows:
        try:
            observation = CostIndexObservationInput.model_validate(raw)
        except ValidationError as exc:
            errors.append({
                "row": row_number,
                "errors": [
                    f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
                    for error in exc.errors()
                ],
            })
        else:
            ready.append((row_number, observation))
    if body.dry_run:
        return {
            "dry_run": True,
            "file_sha256": hashlib.sha256(content).hexdigest(),
            "rows_total": len(rows),
            "rows_valid": len(ready),
            "rows_invalid": len(errors),
            "can_import": bool(ready) and not errors,
            "errors": errors,
        }
    if errors:
        raise HTTPException(
            status_code=422,
            detail={"code": "IMPORT_HAS_INVALID_ROWS", "rows_invalid": len(errors), "errors": errors},
        )
    if not ready:
        raise HTTPException(status_code=422, detail="IMPORT_HAS_NO_VALID_ROWS")

    source_names = {observation.source_name for _, observation in ready}
    batch_id = await _create_import_batch(
        session,
        _tenant_id(auth),
        UUID(auth.user_id),
        "COST_INDEX",
        body.filename,
        content,
        len(ready),
        next(iter(source_names)) if len(source_names) == 1 else None,
    )
    params = [{
        "tenant": _tenant_id(auth),
        "country": observation.country_code,
        "source_name": observation.source_name,
        "source_url": observation.source_url,
        "series_code": observation.series_code,
        "series_name": observation.series_name,
        "region": observation.region_code,
        "period": observation.reference_period,
        "value": observation.index_value,
        "base_period": observation.base_period,
        "published_on": observation.published_on,
        "batch": batch_id,
        "row_number": row_number,
        "user": UUID(auth.user_id),
    } for row_number, observation in ready]
    await session.execute(
        text("""
            INSERT INTO construction_cost_index_observations
                (tenant_id, country_code, source_name, source_url, series_code, series_name,
                 region_code, reference_period, index_value, base_period, published_on,
                 import_batch_id, import_row_number, imported_by)
            VALUES
                (:tenant, :country, :source_name, :source_url, :series_code, :series_name,
                 :region, :period, :value, :base_period, :published_on,
                 :batch, :row_number, :user)
        """),
        params,
    )
    return {
        "dry_run": False,
        "import_batch_id": str(batch_id),
        "file_sha256": hashlib.sha256(content).hexdigest(),
        "rows_imported": len(ready),
    }


@router.get("/cost-indices")
async def list_cost_indices(
    country_code: Literal["CO", "PE"],
    series_code: str | None = Query(default=None, max_length=120),
    region_code: str | None = Query(default=None, max_length=32),
    limit: int = Query(default=100, ge=1, le=500),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    rows = (
        await session.execute(
            text("""
                SELECT id, country_code, source_name, source_url, series_code, series_name,
                       region_code, reference_period, index_value::text AS index_value,
                       base_period, published_on, imported_at
                FROM construction_cost_index_observations
                WHERE tenant_id=:tenant AND country_code=:country
                  AND (CAST(:series AS varchar) IS NULL OR series_code=CAST(:series AS varchar))
                  AND region_code IS NOT DISTINCT FROM CAST(:region AS varchar)
                ORDER BY reference_period DESC, series_code
                LIMIT :limit
            """),
            {
                "tenant": _tenant_id(auth),
                "country": country_code,
                "series": series_code,
                "region": region_code,
                "limit": limit,
            },
        )
    ).mappings().all()
    return [dict(row) for row in rows]


@router.post("/materials/{material_id}/price-observations", status_code=201)
async def add_price_observation(
    material_id: UUID,
    body: PriceObservationInput,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    tenant = _tenant_id(auth)
    material = (
        await session.execute(
            text("""
                SELECT 1 FROM construction_materials
                WHERE tenant_id=:tenant AND id=:material AND country_code=:country
            """),
            {"tenant": tenant, "material": material_id, "country": body.country_code},
        )
    ).scalar_one_or_none()
    if material is None:
        raise HTTPException(status_code=404, detail="MATERIAL_NOT_FOUND_FOR_COUNTRY")

    row = (
        await session.execute(
            text("""
                INSERT INTO construction_material_price_observations
                    (tenant_id, material_id, country_code, region_code, currency, unit_price,
                     source_type, source_name, source_url, source_reference, observed_on, valid_until,
                     tax_treatment, tax_code, notes, imported_by)
                VALUES
                    (:tenant, :material, :country, :region, :currency, :price,
                     :source_type, :source_name, :source_url, :source_reference, :observed_on, :valid_until,
                     :tax_treatment, :tax_code, :notes, :user)
                RETURNING id, material_id, country_code, region_code, currency, unit_price::text AS unit_price,
                          source_type, source_name, source_url, source_reference, observed_on,
                          valid_until, tax_treatment, tax_code, imported_at
            """),
            {
                "tenant": tenant,
                "material": material_id,
                "country": body.country_code,
                "region": body.region_code,
                "currency": body.currency,
                "price": body.unit_price,
                "source_type": body.source_type,
                "source_name": body.source_name,
                "source_url": body.source_url,
                "source_reference": body.source_reference,
                "observed_on": body.observed_on,
                "valid_until": body.valid_until,
                "tax_treatment": body.tax_treatment,
                "tax_code": body.tax_code,
                "notes": body.notes,
                "user": UUID(auth.user_id),
            },
        )
    ).mappings().one()
    return dict(row)


@router.get("/materials/{material_id}/price-observations/{observation_id}/tax-estimate")
async def estimate_observation_tax(
    material_id: UUID,
    observation_id: UUID,
    company_id: UUID | None = None,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    observation = (
        await session.execute(
            text("""
                SELECT unit_price, currency, tax_treatment, tax_code, observed_on
                FROM construction_material_price_observations
                WHERE tenant_id=:tenant AND material_id=:material AND id=:observation
            """),
            {
                "tenant": _tenant_id(auth),
                "material": material_id,
                "observation": observation_id,
            },
        )
    ).mappings().one_or_none()
    if observation is None:
        raise HTTPException(status_code=404, detail="PRICE_OBSERVATION_NOT_FOUND")

    base = Decimal(str(observation["unit_price"]))
    if observation["tax_treatment"] == "INCLUDED":
        return {
            "status": "TAX_INCLUDED_IN_SOURCE_PRICE",
            "currency": observation["currency"],
            "base_amount": format(base, "f"),
            "tax_amount": None,
            "total_amount": format(base, "f"),
            "tax_code": observation["tax_code"],
        }
    if observation["tax_treatment"] == "UNKNOWN":
        return {
            "status": "TAX_TREATMENT_UNKNOWN",
            "currency": observation["currency"],
            "base_amount": format(base, "f"),
            "tax_amount": None,
            "total_amount": None,
            "tax_code": observation["tax_code"],
        }
    if not observation["tax_code"]:
        raise HTTPException(status_code=409, detail="TAX_CODE_REQUIRED_FOR_EXCLUDED_TAX")

    try:
        tax = await TaxDeterminationService().determine(
            session,
            _tenant_id(auth),
            company_id,
            observation["observed_on"],
            base,
            observation["tax_code"],
        )
    except ValueError as exc:
        if str(exc).startswith("tax rule not configured:"):
            raise HTTPException(status_code=409, detail="TAX_RULE_NOT_CONFIGURED_FOR_DATE") from exc
        raise
    return {
        "status": "TAX_CALCULATED_FROM_CONFIGURED_RULE",
        "currency": observation["currency"],
        "base_amount": format(base, "f"),
        "tax_amount": format(tax, "f"),
        "total_amount": format(base + tax, "f"),
        "tax_code": observation["tax_code"],
    }


@router.put("/models/{model_version_id}/elements/{global_id}/material-selection")
async def set_material_selection(
    model_version_id: UUID,
    body: MaterialSelectionInput,
    global_id: str = Path(min_length=1, max_length=64),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    tenant = _tenant_id(auth)
    element = (
        await session.execute(
            text("""
                SELECT 1
                FROM twin_ifc_entities e
                JOIN twin_model_versions v
                  ON v.tenant_id=e.tenant_id AND v.id=e.model_version_id
                WHERE e.tenant_id=:tenant AND e.model_version_id=:model AND e.global_id=:guid
            """),
            {"tenant": tenant, "model": model_version_id, "guid": global_id},
        )
    ).scalar_one_or_none()
    if element is None:
        raise HTTPException(status_code=404, detail="MODEL_ELEMENT_NOT_FOUND")

    if body.material_id is not None:
        material = (
            await session.execute(
                text("SELECT 1 FROM construction_materials WHERE tenant_id=:tenant AND id=:material AND active"),
                {"tenant": tenant, "material": body.material_id},
            )
        ).scalar_one_or_none()
        if material is None:
            raise HTTPException(status_code=404, detail="ACTIVE_MATERIAL_NOT_FOUND")

    row = (
        await session.execute(
            text("""
                INSERT INTO twin_bim_material_selections
                    (tenant_id, model_version_id, element_global_id, material_id,
                     not_applicable, selection_note, selected_by)
                VALUES (:tenant, :model, :guid, :material, :not_applicable, :note, :user)
                ON CONFLICT (tenant_id, model_version_id, element_global_id)
                DO UPDATE SET material_id=EXCLUDED.material_id,
                              not_applicable=EXCLUDED.not_applicable,
                              selection_note=EXCLUDED.selection_note,
                              selected_by=EXCLUDED.selected_by,
                              selected_at=now()
                RETURNING id, model_version_id, element_global_id, material_id,
                          not_applicable, selection_note, selected_at
            """),
            {
                "tenant": tenant,
                "model": model_version_id,
                "guid": global_id,
                "material": body.material_id,
                "not_applicable": body.not_applicable,
                "note": body.selection_note,
                "user": UUID(auth.user_id),
            },
        )
    ).mappings().one()
    return dict(row)


@router.get("/models/{model_version_id}/material-selections")
async def list_material_selections(
    model_version_id: UUID,
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
):
    rows = (
        await session.execute(
            text("""
                SELECT s.element_global_id, s.material_id, s.not_applicable, s.selection_note,
                       s.selected_at, m.country_code, m.code, m.name, m.category, m.unit
                FROM twin_bim_material_selections s
                LEFT JOIN construction_materials m
                  ON m.tenant_id=s.tenant_id AND m.id=s.material_id
                WHERE s.tenant_id=:tenant AND s.model_version_id=:model
                ORDER BY s.element_global_id
            """),
            {"tenant": _tenant_id(auth), "model": model_version_id},
        )
    ).mappings().all()
    return [dict(row) for row in rows]
