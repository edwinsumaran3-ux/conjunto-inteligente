from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from backend.app.api.deps import AuthContext
from backend.app.modules.digital_twin.api.takeoff_router import get_latest_takeoff_run


def _session_for(row):
    result = MagicMock()
    result.mappings.return_value.first.return_value = row
    session = MagicMock()
    session.execute = AsyncMock(return_value=result)
    return session


@pytest.mark.asyncio
async def test_latest_takeoff_run_reports_budget_count_for_selected_model():
    tenant_id, model_id, run_id = uuid4(), uuid4(), uuid4()
    session = _session_for({
        "id": run_id,
        "status": "completed",
        "costing_status": "DIAGNOSTIC_PROPOSED",
        "budget_line_count": 70,
    })

    result = await get_latest_takeoff_run(
        model_id,
        AuthContext(str(tenant_id), "user-1", roles=frozenset({"bim:takeoff:read"})),
        session,
    )

    assert result == {
        "model_version_id": str(model_id),
        "run_id": str(run_id),
        "status": "completed",
        "costing_status": "DIAGNOSTIC_PROPOSED",
        "budget_line_count": 70,
    }
    query, params = session.execute.await_args.args
    assert "ORDER BY r.created_at DESC, r.id DESC" in str(query)
    assert params == {"tenant": tenant_id, "model_version_id": model_id}


@pytest.mark.asyncio
async def test_latest_takeoff_run_reports_missing_budget_without_fabricating_a_run():
    tenant_id, model_id = uuid4(), uuid4()

    result = await get_latest_takeoff_run(
        model_id,
        AuthContext(str(tenant_id), "user-1", roles=frozenset({"bim:takeoff:read"})),
        _session_for(None),
    )

    assert result == {
        "model_version_id": str(model_id),
        "run_id": None,
        "status": None,
        "costing_status": None,
        "budget_line_count": 0,
    }
