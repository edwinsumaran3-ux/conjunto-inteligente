from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
MOSQUITTO_CONFIGS = [
    REPOSITORY_ROOT
    / "integrations/vigilancia-sistema/infrastructure/mosquitto/mosquitto.conf",
    REPOSITORY_ROOT / "edge/gateway/conjunto/infra/mosquitto/mosquitto.conf",
    REPOSITORY_ROOT
    / "edge/gateway/conjunto/edge/infra/mosquitto/mosquitto.prod.conf",
    REPOSITORY_ROOT / "edge/conjunto-cxx/infra/mosquitto/mosquitto.conf",
]


@pytest.mark.parametrize("config_path", MOSQUITTO_CONFIGS)
def test_mosquitto_listeners_require_auth_and_tls(config_path):
    directives = {
        line.split(maxsplit=1)[0]: line.split(maxsplit=1)[1]
        for line in config_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }

    assert directives["allow_anonymous"] == "false"
    assert "8883" in directives["listener"]
    assert directives["password_file"]
    assert directives["acl_file"]
    assert directives["cafile"]
    assert directives["certfile"]
    assert directives["keyfile"]
