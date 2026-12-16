import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(
    0,
    str(
        Path(__file__).resolve().parents[1]
        / "services"
        / "agent-orchestrator"
        / "src"
    ),
)
from operator_auth import read_guard


def test_sensitive_reads_fail_closed_even_when_legacy_toggle_is_false(monkeypatch):
    monkeypatch.delenv("OPERATOR_TOKEN", raising=False)
    monkeypatch.setenv("REQUIRE_AUTH_FOR_READS", "false")

    with pytest.raises(HTTPException) as error:
        read_guard(None)

    assert error.value.status_code == 503


def test_sensitive_reads_require_the_configured_operator_token(monkeypatch):
    monkeypatch.setenv("OPERATOR_TOKEN", "test-token")

    with pytest.raises(HTTPException) as error:
        read_guard("wrong-token")

    assert error.value.status_code == 401
    assert read_guard("test-token") == "operator"
