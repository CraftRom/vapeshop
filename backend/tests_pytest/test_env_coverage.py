"""ENV з панелі: діє для всього коду, маскується в журналі, бот підключається легко."""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

import httpx
import pytest

from shop import env_catalog, env_store

ROOT = Path(__file__).resolve().parents[1]
# Лише сервер: шляхи, режим запуску, аварійний вихід, тестове оточення.
# SITE_DOMAIN — домен сайту, який віддає nginx: міняється разом із деплоєм.
SERVER_ONLY = {"ELFAR_DATA_ROOT", "ELFAR_ENV_DIR", "ELFAR_SUPERVISED", "ENV_OVERRIDES_DISABLED",
               "SITE_DOMAIN", "QA_DATA_DIR", "ADMIN_CHAT_ID", "DATABASE_URL", "PGPASSWORD"}
TOKEN = "123456789:" + "A" * 35


@pytest.fixture
def env_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("ELFAR_ENV_DIR", str(tmp_path))
    monkeypatch.delenv("ENV_OVERRIDES_DISABLED", raising=False)
    monkeypatch.setattr(env_store, "_baseline", {})
    monkeypatch.setattr(env_store, "_exported", set())
    monkeypatch.setattr(env_store, "_loaded", None)
    yield tmp_path


def _write(directory: Path, values: dict) -> None:
    (directory / "overrides.json").write_text(json.dumps({"version": 1, "values": values}))


def test_every_environment_read_is_manageable_or_server_only():
    """Нова змінна, яку код читає з оточення, не загубиться повз панель."""
    pattern = re.compile(r"""os\.(?:environ\.get|getenv|environ\[)\(?["']([A-Z0-9_]+)["']""")
    payments = re.compile(r"""_env\(["']([A-Z0-9_]+)["']\)""")
    found = set()
    for folder in ("shop", "api", "bot", "scheduler", "maintenance"):
        for path in (ROOT / folder).rglob("*.py"):
            text = path.read_text()
            found |= set(pattern.findall(text)) | set(payments.findall(text))
    unknown = sorted(k for k in found if k not in SERVER_ONLY and not env_catalog.known(k.lower()))
    assert not unknown, f"додайте в env_catalog.EXTRA або SERVER_ONLY: {unknown}"


def test_panel_values_reach_os_environ_only_for_known_keys(env_dir, monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.delenv("PROMO_CONTROLLER_URL", raising=False)
    path_before = os.environ.get("PATH")
    _write(env_dir, {"log_level": "DEBUG", "promo_controller_url": "http://promo:8787", "path": "/evil",
                     "ld_preload": "/evil.so"})
    try:
        env_store.apply_to_environ()
        assert os.environ["LOG_LEVEL"] == "DEBUG", "панель перекриває .env навіть для коду, що читає оточення"
        assert os.environ["PROMO_CONTROLLER_URL"] == "http://promo:8787"
        assert os.environ.get("PATH") == path_before and "LD_PRELOAD" not in os.environ
        assert env_store.baseline("log_level") == "INFO"
        assert env_store.baseline("promo_controller_url") is None
    finally:
        os.environ.pop("PROMO_CONTROLLER_URL", None)


def test_disabled_layer_changes_nothing(env_dir, monkeypatch):
    monkeypatch.setenv("ENV_OVERRIDES_DISABLED", "1")
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    _write(env_dir, {"log_level": "DEBUG"})
    env_store.apply_to_environ()
    assert os.environ["LOG_LEVEL"] == "INFO"


def test_bot_token_from_panel_is_masked_in_logs(env_dir, monkeypatch):
    from shop.logging_setup import redact as redact_text
    monkeypatch.delenv("BOT_TOKEN", raising=False)
    monkeypatch.delenv("PROMO_CONTROLLER_TOKEN", raising=False)
    _write(env_dir, {"promo_controller_token": "very-private-promo-token", "bot_token": TOKEN})
    try:
        env_store.apply_to_environ()
        assert "very-private-promo-token" not in redact_text("auth very-private-promo-token")
        assert TOKEN not in redact_text("token " + TOKEN)
    finally:
        os.environ.pop("PROMO_CONTROLLER_TOKEN", None)


def test_extra_values_are_validated():
    assert env_catalog.normalize("alerts", "false") == "0"
    assert env_catalog.normalize("login_max_attempts", "5") == "5"
    for name, bad in [("login_max_attempts", "1"), ("elfar_site_url", "http://x.ua"),
                      ("promo_controller_url", "file:///etc/passwd"), ("elfar_google_client_id", "x")]:
        with pytest.raises(env_catalog.EnvValueError):
            env_catalog.normalize(name, bad)
    assert env_catalog.normalize("promo_controller_url", "http://promo-controller:8787") == "http://promo-controller:8787"


def test_reset_is_checked_against_env_not_old_panel_value(env_dir, monkeypatch):
    """Прибрана з панелі змінна перевіряється зі значенням із .env."""
    from shop.config import Settings
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    _write(env_dir, {"log_level": "DEBUG"})
    env_store.apply_to_environ()
    seen = {}
    real = Settings.__init__

    def spy(self, **kwargs):
        real(self, **kwargs)
        seen["level"] = self.log_level
    monkeypatch.setattr(Settings, "__init__", spy)
    try:
        env_catalog.check_whole(Settings, {"jwt_secret": "x" * 40, "dashboard_password": "Strong-pass-2026",
                                           "public_url": "https://a.example"})
    except env_catalog.EnvValueError:
        pass
    assert seen["level"] == "INFO"


def _transport(status: int, body: dict | None = None, error: Exception | None = None):
    def handler(request: httpx.Request):
        assert request.url.host == "api.telegram.org" and request.url.path.endswith("/getMe")
        if error:
            raise error
        return httpx.Response(status, json=body or {})
    return httpx.MockTransport(handler)


def test_bot_check_reports_name_and_errors():
    from shop.services import bot_check
    ok = asyncio.run(bot_check.check(TOKEN, transport=_transport(200, {"ok": True, "result": {
        "id": 1, "is_bot": True, "first_name": "Accord", "username": "accord_shop_bot"}})))
    assert ok["username"] == "accord_shop_bot" and ok["link"] == "https://t.me/accord_shop_bot"
    for token, transport, text in [
        ("", None, "не задано"),
        ("bad/../token", None, "формат"),
        (TOKEN, _transport(401, {"ok": False}), "не прийняв"),
        (TOKEN, _transport(0, error=httpx.ConnectError("down")), "не відповідає"),
    ]:
        with pytest.raises(bot_check.BotCheckError, match=text):
            asyncio.run(bot_check.check(token, transport=transport))


def test_bot_check_is_rate_limited(monkeypatch):
    from shop.services import bot_check
    monkeypatch.setattr(bot_check, "_calls", {})
    assert all(bot_check.allowed("root") for _ in range(bot_check.LIMIT))
    assert not bot_check.allowed("root") and bot_check.allowed("other")


def test_bot_waits_for_token_instead_of_crash_loop(monkeypatch):
    import bot.__main__ as bot_main

    from aiogram.exceptions import TelegramUnauthorizedError
    from aiogram.methods import GetMe

    class Revoked:
        async def get_me(self):
            raise TelegramUnauthorizedError(method=GetMe(), message="Unauthorized")
    assert asyncio.run(bot_main.connect(Revoked(), "https://elfar.pp.ua")) is None

    waited = []

    async def fake_wait(reason):
        waited.append(reason)
    monkeypatch.setattr(bot_main, "wait_for_token", fake_wait)
    monkeypatch.setattr(bot_main.settings, "bot_token", "")
    asyncio.run(bot_main.main())
    assert waited == ["BOT_TOKEN не задано"]
