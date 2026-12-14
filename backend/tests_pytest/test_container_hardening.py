"""Жоден контейнер продакшну не отримує нових привілеїв (setuid), а статика й nginx — лише потрібні права."""
from pathlib import Path

import yaml

COMPOSE = Path(__file__).resolve().parents[2] / "deploy/docker-compose.prod.yml"
NGINX_CAPS = {"CHOWN", "DAC_OVERRIDE", "SETUID", "SETGID", "NET_BIND_SERVICE", "KILL"}


def _services():
    return yaml.safe_load(COMPOSE.read_text())["services"]


def test_every_service_has_no_new_privileges():
    missing = [name for name, svc in _services().items() if "no-new-privileges:true" not in (svc.get("security_opt") or [])]
    assert not missing, f"без no-new-privileges: {missing}"


def test_nginx_containers_keep_only_needed_capabilities():
    services = _services()
    for name in ("nginx", "dashboard", "miniapp", "vapora-website"):
        assert services[name]["cap_drop"] == ["ALL"], name
        assert set(services[name]["cap_add"]) <= NGINX_CAPS, name
