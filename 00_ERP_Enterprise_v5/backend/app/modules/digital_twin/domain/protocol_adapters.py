"""Protocol-neutral telemetry normalization for operational digital-twin adapters."""
from __future__ import annotations

from datetime import datetime
from typing import Any

SUPPORTED_PROTOCOLS = {"MQTT", "OPC_UA", "BMS", "MODBUS", "SCADA"}
ALIASES = {
    "OPC-UA": "OPC_UA",
    "OPCUA": "OPC_UA",
    "BACNET": "BMS",
    "BACNET_IP": "BMS",
    "MODBUS_TCP": "MODBUS",
    "MODBUS_RTU": "MODBUS",
}


def normalize_protocol_name(protocol: str) -> str:
    name = str(protocol or "").strip().upper().replace("-", "_").replace(" ", "_")
    name = ALIASES.get(name, name)
    if name not in SUPPORTED_PROTOCOLS:
        raise ValueError("UNSUPPORTED_PROTOCOL")
    return name


def normalize_protocol_sample(
    *,
    protocol: str,
    value: float,
    unit: str | None,
    observed_at: datetime,
    source: str,
    source_message_id: str | None = None,
    source_quality: str = "GOOD",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    normalized_protocol = normalize_protocol_name(protocol)
    if not isinstance(value, (int, float)):
        raise ValueError("INVALID_VALUE")
    if not source or not str(source).strip():
        raise ValueError("MISSING_SOURCE")
    return {
        "value": float(value),
        "unit": unit,
        "observed_at": observed_at,
        "source": str(source).strip(),
        "source_message_id": source_message_id,
        "source_quality": str(source_quality or "GOOD").upper(),
        "metadata": {
            **(metadata or {}),
            "ingestion_protocol": normalized_protocol,
            "integration_status": "adapter-normalized",
        },
    }
