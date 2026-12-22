from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from backend.app.api.deps import AuthContext
from backend.app.modules.digital_twin.api.takeoff_router import (
    TakeoffRunIn,
    create_takeoff_run,
)


def _result(row):
    result = MagicMock()
    result.mappings.return_value.first.return_value = row
    return result


@pytest.mark.asyncio
async def test_create_takeoff_run_queues_draft_document():
    tenant_id, model_id, document_id, run_id = (uuid4() for _ in range(4))
    digest = "a" * 64
    session = MagicMock()
    session.execute = AsyncMock(side_effect=[
        _result({
            "model_version_id": model_id,
            "cde_document_id": document_id,
            "revision": 1,
            "document_sha256": digest,
            "lifecycle_state": "DRAFT",
            "file_sha256": digest,
            "size_bytes": 1024,
        }),
        _result(None),
        _result(None),
    ])
    session.scalar = AsyncMock(return_value=run_id)
    auth = AuthContext(
        str(tenant_id),
        "user-1",
        roles=frozenset({"bim:takeoff:run"}),
    )

    with patch(
        "backend.app.modules.digital_twin.api.takeoff_router.enqueue",
        new_callable=AsyncMock,
    ) as enqueue:
        result = await create_takeoff_run(
            TakeoffRunIn(
                model_version_id=model_id,
                cde_document_id=document_id,
            ),
            "draft-takeoff-1",
            auth,
            session,
        )

    assert result["status"] == "queued"
    assert result["run_id"] == str(run_id)
    enqueue.assert_awaited_once()
