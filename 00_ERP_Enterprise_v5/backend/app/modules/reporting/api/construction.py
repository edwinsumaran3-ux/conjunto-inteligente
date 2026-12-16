from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.deps import AuthContext, get_auth_context, get_tenant_session
from backend.app.modules.reporting.application.construction_report_agent import (
    ConstructionReportModelNotFound,
    build_construction_report,
    render_construction_report_html,
    render_construction_report_xlsx,
)
from backend.app.modules.reporting.application.construction_presentation import (
    render_interactive_proposal_html,
)

router = APIRouter(prefix="/reports/construction", tags=["construction-reporting"])
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _report_snapshot(
    model_version_id: UUID | None,
    auth: AuthContext,
    session: AsyncSession,
) -> dict:
    try:
        return await build_construction_report(
            session,
            UUID(auth.tenant_id),
            model_version_id,
        )
    except ConstructionReportModelNotFound as exc:
        raise HTTPException(status_code=404, detail="BIM_MODEL_NOT_FOUND") from exc


@router.get("")
async def construction_report(
    model_version_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> dict:
    return await _report_snapshot(model_version_id, auth, session)


@router.get("/download.html")
async def construction_report_html(
    model_version_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> Response:
    report = await _report_snapshot(model_version_id, auth, session)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        content=render_interactive_proposal_html(report),
        media_type="text/html; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="informe-construccion-{timestamp}.html"',
        },
    )


@router.get("/download-details.html")
async def construction_report_details_html(
    model_version_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> Response:
    report = await _report_snapshot(model_version_id, auth, session)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        content=render_construction_report_html(report),
        media_type="text/html; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="detalle-construccion-{timestamp}.html"',
        },
    )


@router.get("/download.xlsx")
async def construction_report_xlsx(
    model_version_id: UUID | None = Query(default=None),
    auth: AuthContext = Depends(get_auth_context),
    session: AsyncSession = Depends(get_tenant_session),
) -> Response:
    report = await _report_snapshot(model_version_id, auth, session)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return Response(
        content=render_construction_report_xlsx(report),
        media_type=XLSX_MEDIA_TYPE,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="informe-construccion-{timestamp}.xlsx"',
        },
    )
