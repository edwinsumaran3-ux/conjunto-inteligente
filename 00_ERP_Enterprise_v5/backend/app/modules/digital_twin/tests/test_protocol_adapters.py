from datetime import datetime, timezone

import pytest

from backend.app.modules.digital_twin.domain.protocol_adapters import (
    normalize_protocol_name,
    normalize_protocol_sample,
)


def test_protocol_aliases_normalize_to_supported_names():
    assert normalize_protocol_name('OPC-UA') == 'OPC_UA'
    assert normalize_protocol_name('BACnet') == 'BMS'
    assert normalize_protocol_name('Modbus-TCP') == 'MODBUS'


def test_protocol_sample_keeps_evidence_in_metadata():
    sample = normalize_protocol_sample(
        protocol='MQTT',
        value=42.5,
        unit='degC',
        observed_at=datetime.now(timezone.utc),
        source='edge-01',
        source_message_id='evt-1',
    )
    assert sample['value'] == 42.5
    assert sample['metadata']['ingestion_protocol'] == 'MQTT'
    assert sample['metadata']['integration_status'] == 'adapter-normalized'


def test_unknown_protocol_is_rejected():
    with pytest.raises(ValueError, match='UNSUPPORTED_PROTOCOL'):
        normalize_protocol_name('UNKNOWN')
